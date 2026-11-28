"""명함 사진 테스트: 사용자가 직접 붙인 사진, 교환으로 받은 사진 복사본, 보낸 사람이 사진을 지우거나 바꾸거나
비공개로 돌리면 복사본을 지우는 규칙, 합치기·되돌리기·명함 삭제와 사진, 주소(API). 메모리와 PostgreSQL을 같은 시험으로 돌린다."""

import io
import threading
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image
from fastapi.testclient import TestClient
from test_repository_contract import U1, U2, U3, _empty_pg_store, pg_database  # noqa: F401

from namecard_server.cards.application import CardService
from namecard_server.cards.domain import (
    CARD_PHOTO_EDGE,
    CardFields,
    CardNotFound,
    CardPhotoNotFound,
    CardPhotoRejected,
    MergeRequest,
)
from namecard_server.cards.infra.memory import InMemoryCardRepository, InMemoryProcessedRequests
from namecard_server.cards.infra.photos import InMemoryCardPhotoStore, PillowCardPhotoProcessor, PostgresCardPhotoStore
from namecard_server.exchanges.application import ExchangeService
from namecard_server.exchanges.domain import DEFAULT_PUBLIC, CardContent, Channel
from namecard_server.exchanges.infra.memory import InMemoryExchangeRepository
from namecard_server.exchanges.infra.photo import PillowPhotoProcessor
from namecard_server.exchanges.infra.postgres import PostgresExchangeRepository
from namecard_server.main import create_app
from namecard_server.meetings.application import MeetingService
from namecard_server.meetings.infra.memory import InMemoryMeetingRepository, InMemoryMeetingRequests
from namecard_server.meetings.infra.postgres import PostgresMeetingRepository, PostgresMeetingRequests
from namecard_server.relations.application import RelationService
from namecard_server.relations.infra.memory import InMemoryRelationRepository
from namecard_server.relations.infra.postgres import PostgresRelationRepository
from namecard_server.shared.config import Settings

T0 = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)
SECRET_MAKE = "SecretPhoneMaker"
NO_PHOTO = ["name", "company", "title"]  # 사진을 뺀 공개 칸


@dataclass
class Clock:
    now: datetime = T0

    def __call__(self) -> datetime:
        return self.now


@dataclass
class World:
    ex: ExchangeService
    cards: CardService
    clock: Clock
    db: object | None = None


@pytest.fixture(params=["memory", "postgres"])
def w(request: pytest.FixtureRequest) -> World:
    clock = Clock()
    if request.param == "memory":
        card_repo = InMemoryCardRepository()
        cards = CardService(
            card_repo, InMemoryProcessedRequests(), clock=clock,
            photos=InMemoryCardPhotoStore(card_repo), photo_processor=PillowCardPhotoProcessor(),
        )
        meetings = MeetingService(InMemoryMeetingRepository(), InMemoryMeetingRequests(), cards, clock=clock)
        relations = RelationService(InMemoryRelationRepository(), cards, meetings, clock=clock)
        repo = InMemoryExchangeRepository()
        tx: Callable = nullcontext
        db = None
    else:
        db = request.getfixturevalue("pg_database")
        store = _empty_pg_store(db)
        with db.connection() as conn:
            conn.execute("TRUNCATE my_cards, my_card_photos, exchange_requests, card_photos")
        cards = CardService(
            store.cards, store.processed, clock=clock, transaction=db.transaction,
            photos=PostgresCardPhotoStore(db), photo_processor=PillowCardPhotoProcessor(),
        )
        meetings = MeetingService(
            PostgresMeetingRepository(db), PostgresMeetingRequests(db), cards, clock=clock, transaction=db.transaction
        )
        relations = RelationService(PostgresRelationRepository(db), cards, meetings, clock=clock, transaction=db.transaction)
        repo = PostgresExchangeRepository(db)
        tx = db.transaction
    cards.attach_links(meetings)
    cards.attach_links(relations, "relations")
    ex = ExchangeService(repo, cards, relations, clock=clock, transaction=tx, photos=PillowPhotoProcessor())
    return World(ex, cards, clock, db)


def _image(color: tuple[int, int, int] = (200, 30, 30), size: tuple[int, int] = (800, 600), exif: bool = False) -> bytes:
    picture = Image.new("RGB", size, color)
    buf = io.BytesIO()
    if exif:
        data = Image.Exif()
        data[0x010F] = SECRET_MAKE  # 기기 제조사
        data.get_ifd(0x8825)[1] = "N"  # 위치(GPS) 정보
        picture.save(buf, format="JPEG", exif=data)
    else:
        picture.save(buf, format="PNG")
    return buf.getvalue()


def _exchange(w: World, a_public: list[str] | None = None, b_public: list[str] | None = None) -> tuple[str, str]:
    """U1(주인)과 U2(요청한 사람)가 교환한다. 두 사람 모두 사진을 올려 둔다.
    (U1이 받은 U2의 명함 번호, U2가 받은 U1의 명함 번호)."""
    a = w.ex.save_my_card(U1, CardContent(name="김주인", company="가"), a_public)
    w.ex.save_my_card(U2, CardContent(name="이요청", company="나"), b_public)
    w.ex.set_photo(U1, _image((10, 200, 10)))
    w.ex.set_photo(U2, _image((10, 10, 200)))
    r = w.ex.request_exchange(U2, a.link_token, Channel.QR)
    done = w.ex.approve(U1, r.id)
    return done.card_id, done.request.requester_card_id


# --- 사용자가 직접 붙인 사진 ---


def test_set_photo_strips_metadata_and_makes_square(w: World):
    card = w.cards.register(U1, CardFields(name="김민수"))
    photo_id = w.cards.set_photo(U1, card.id, _image(exif=True, size=(1600, 900)))
    photo = w.cards.photo(U1, card.id)
    assert photo.photo_id == photo_id and photo.source_user_id is None
    opened = Image.open(io.BytesIO(photo.jpeg))
    assert opened.format == "JPEG" and opened.size == (CARD_PHOTO_EDGE, CARD_PHOTO_EDGE)
    assert SECRET_MAKE.encode() not in photo.jpeg and not opened.getexif()
    assert w.cards.photo_ids(U1) == {card.id: photo_id}
    assert w.cards.get(U1, card.id).version == 1  # 사진은 명함 판 번호를 올리지 않는다

    w.cards.remove_photo(U1, card.id)
    with pytest.raises(CardPhotoNotFound):
        w.cards.photo(U1, card.id)
    assert w.cards.photo_ids(U1) == {}


def test_photo_is_only_for_the_owner(w: World):
    card = w.cards.register(U1, CardFields(name="김민수"))
    w.cards.set_photo(U1, card.id, _image())
    with pytest.raises(CardNotFound):
        w.cards.photo(U2, card.id)
    with pytest.raises(CardNotFound):
        w.cards.set_photo(U2, card.id, _image())
    with pytest.raises(CardNotFound):
        w.cards.remove_photo(U2, card.id)
    assert w.cards.photo_ids(U2) == {}
    assert w.cards.photo(U1, card.id)  # 남이 건드려도 그대로다


def test_set_photo_rejects_fake_and_huge_images(w: World):
    card = w.cards.register(U1, CardFields(name="김민수"))
    with pytest.raises(CardPhotoRejected) as fake:
        w.cards.set_photo(U1, card.id, b"\xff\xd8\xff" + b"not really a jpeg" * 10)
    assert fake.value.code == "unsupported_photo"
    with pytest.raises(CardPhotoRejected) as text:
        w.cards.set_photo(U1, card.id, b"hello")
    assert text.value.code == "unsupported_photo"
    with pytest.raises(CardPhotoRejected) as big:
        w.cards.set_photo(U1, card.id, b"\xff\xd8\xff" + b"0" * (1024 * 1024))
    assert big.value.code == "photo_too_large"


def test_deleting_card_deletes_photo(w: World):
    card = w.cards.register(U1, CardFields(name="김민수"))
    w.cards.set_photo(U1, card.id, _image())
    w.cards.delete(U1, card.id)
    assert w.cards._photos.photo_id_of(U1, card.id) is None  # noqa: SLF001  줄째 지워졌다


def test_live_photo_id_reads_number_only_for_live_cards(w: World):
    first, second = _two_cards(w)
    store = w.cards._photos  # noqa: SLF001
    assert store.live_photo_id(U1, first) is None
    photo_id = w.cards.set_photo(U1, first, _image())
    other = w.cards.set_photo(U1, second, _image((2, 2, 2)))
    assert store.live_photo_id(U1, first) == photo_id
    assert store.live_photo_id(U2, first) is None  # 남의 명함 번호로는 못 본다
    w.cards.set_photo(U1, second, _image((3, 3, 3)))  # 바꾸면 새 번호
    assert store.live_photo_id(U1, second) not in (None, other)
    _merge(w, first, second)  # second는 접혀 사라지고 사진은 되돌리기용으로 남는다
    assert store.photo_id_of(U1, second) is not None
    assert store.live_photo_id(U1, second) is None


# --- 교환으로 받은 사진 복사본 ---


def test_exchange_copies_public_photos_both_ways(w: World):
    for_owner, for_requester = _exchange(w)
    got_b = w.cards.photo(U1, for_owner)
    got_a = w.cards.photo(U2, for_requester)
    assert got_b.source_user_id == U2 and got_a.source_user_id == U1
    assert got_b.jpeg == w.ex._exchanges.get_photo(U2)  # noqa: SLF001  교환 순간의 사진
    assert got_a.jpeg == w.ex._exchanges.get_photo(U1)  # noqa: SLF001


def test_exchange_does_not_copy_private_photo(w: World):
    for_owner, for_requester = _exchange(w, a_public=NO_PHOTO)
    assert w.cards.photo_id(U2, for_requester) is None  # U1은 사진을 공개하지 않았다
    assert w.cards.photo_id(U1, for_owner) is not None  # U2는 공개했다(기본값)


def test_mutual_request_copies_photos(w: World):
    a = w.ex.save_my_card(U1, CardContent(name="김주인"))
    b = w.ex.save_my_card(U2, CardContent(name="이요청"))
    w.ex.set_photo(U1, _image((10, 200, 10)))
    w.ex.set_photo(U2, _image((10, 10, 200)))
    w.ex.request_exchange(U2, a.link_token, Channel.QR)
    done = w.ex.request_exchange(U1, b.link_token, Channel.QR)  # 서로 요청: 바로 교환(돌려준 요청은 U1이 받은 쪽)
    assert done.owner_id == U1
    assert w.cards.photo(U1, done.owner_card_id).source_user_id == U2
    assert w.cards.photo(U2, done.requester_card_id).source_user_id == U1


@pytest.mark.parametrize("change", ["remove", "replace", "make_private"])
def test_sender_photo_change_removes_all_copies(w: World, change: str):
    for_owner, for_requester = _exchange(w)
    # U3도 U1과 교환해 U1의 사진 복사본을 받는다
    w.ex.save_my_card(U3, CardContent(name="박셋째"))
    r = w.ex.request_exchange(U3, w.ex.my_card(U1).link_token, Channel.QR)
    for_u3 = w.ex.approve(U1, r.id).request.requester_card_id
    assert w.cards.photo_id(U3, for_u3) is not None

    if change == "remove":
        w.ex.remove_photo(U1)
    elif change == "replace":
        w.ex.set_photo(U1, _image((255, 255, 0)))
    else:
        w.ex.save_my_card(U1, CardContent(name="김주인", company="가"), NO_PHOTO)

    assert w.cards.photo_id(U2, for_requester) is None
    assert w.cards.photo_id(U3, for_u3) is None
    assert w.cards.get(U2, for_requester).fields.name == "김주인"  # 명함은 남고 사진만 지워진다
    assert w.cards.photo_id(U1, for_owner) is not None  # 다른 사람(U2)에게서 받은 사진은 그대로다


def test_saving_card_without_photo_change_keeps_copies(w: World):
    _, for_requester = _exchange(w)
    w.ex.save_my_card(U1, CardContent(name="김주인", company="새 회사"))  # 공개 칸을 그대로 두고 칸만 고친다
    assert w.cards.photo_id(U2, for_requester) is not None


def test_user_replaced_photo_survives_sender_changes(w: World):
    _, for_requester = _exchange(w)
    mine = w.cards.set_photo(U2, for_requester, _image((1, 2, 3)))  # 받은 명함에 사용자가 직접 바꿔 붙임
    assert w.cards.photo(U2, for_requester).source_user_id is None
    w.ex.remove_photo(U1)
    assert w.cards.photo_id(U2, for_requester) == mine


def test_erase_owner_takes_my_card_lock_before_touching_copies(w: World):
    """계정 삭제도 승인·사진 바꾸기처럼 내 전자명함 줄을 먼저 잠근다. 순서가 엇갈리면 PostgreSQL이 교착으로 하나를 끊는다."""
    _, for_requester = _exchange(w)
    if w.db is None:  # 메모리 저장소: 부르는 순서를 기록해 본다
        calls: list[str] = []
        lock, forget = w.ex._exchanges.lock_my_card, w.cards.forget_photos_from  # noqa: SLF001
        w.ex._exchanges.lock_my_card = lambda u: (calls.append("lock"), lock(u))[1]  # noqa: SLF001
        w.cards.forget_photos_from = lambda u: (calls.append("forget"), forget(u))[1]
        w.ex.erase_owner(U1)
        assert calls[:2] == ["lock", "forget"]
    else:  # PostgreSQL: 다른 연결이 U1 전자명함 줄을 잡고 있으면 복사본에 손대기 전에 기다려야 한다
        with w.db._pool.connection() as holder:  # noqa: SLF001
            holder.execute("SELECT 1 FROM my_cards WHERE user_id = %s FOR UPDATE", (U1,))
            worker = threading.Thread(target=w.ex.erase_owner, args=(U1,))
            worker.start()
            worker.join(timeout=0.5)
            assert worker.is_alive()  # 잠금을 기다리는 중
            # 작업자가 복사본 줄을 먼저 지웠다면 그 줄이 잠겨 있어 NOWAIT가 바로 실패한다
            rows = holder.execute(
                "SELECT card_id FROM card_photos WHERE source_user_id = %s FOR UPDATE NOWAIT", (U1,)
            ).fetchall()
            assert len(rows) == 1
        worker.join(timeout=10)
        assert not worker.is_alive()
    assert w.cards.photo_id(U2, for_requester) is None


def test_sender_account_erasure_removes_copies(w: World):
    for_owner, for_requester = _exchange(w)
    w.ex.erase_owner(U1)
    assert w.cards.photo_id(U2, for_requester) is None
    assert w.cards.photo_id(U1, for_owner) is not None  # U1 자신의 명함 정리는 명함 모듈의 일이다


# --- 합치기와 되돌리기 ---


def _two_cards(w: World) -> tuple[str, str]:
    first = w.cards.register(U1, CardFields(name="김민수", company="가"))
    w.clock.now += timedelta(seconds=1)
    second = w.cards.register(U1, CardFields(name="김민수", company="나"))
    return first.id, second.id


def _merge(w: World, first: str, second: str, key: str = "m1"):
    a, b = w.cards.get(U1, first), w.cards.get(U1, second)
    return w.cards.merge(U1, MergeRequest(a.id, a.version, b.id, b.version), key)


def test_merge_moves_photo_when_kept_card_has_none_and_undo_moves_back(w: World):
    first, second = _two_cards(w)
    photo_id = w.cards.set_photo(U1, second, _image())
    result = _merge(w, first, second)
    assert result.card.id == first
    assert w.cards.photo_id(U1, first) == photo_id
    w.cards.undo_merge(U1, result.merge_id, "u1")
    assert w.cards.photo_id(U1, second) == photo_id
    assert w.cards.photo_id(U1, first) is None


def test_merge_keeps_kept_card_photo_and_undo_revives_other(w: World):
    first, second = _two_cards(w)
    kept = w.cards.set_photo(U1, first, _image((1, 1, 1)))
    other = w.cards.set_photo(U1, second, _image((2, 2, 2)))
    result = _merge(w, first, second)
    assert w.cards.photo_ids(U1) == {first: kept}
    w.cards.undo_merge(U1, result.merge_id, "u1")
    assert w.cards.photo_ids(U1) == {first: kept, second: other}


def test_parked_photo_is_purged_after_undo_deadline(w: World):
    first, second = _two_cards(w)
    w.cards.set_photo(U1, first, _image((1, 1, 1)))
    w.cards.set_photo(U1, second, _image((2, 2, 2)))
    _merge(w, first, second)
    w.cards.purge_expired_merges()  # 아직 되돌릴 수 있어 남긴다
    assert w.cards._photos.photo_id_of(U1, second) is not None  # noqa: SLF001
    w.clock.now += timedelta(days=31)
    w.cards.purge_expired_merges()
    assert w.cards._photos.photo_id_of(U1, second) is None  # noqa: SLF001
    assert w.cards.photo_id(U1, first) is not None


def test_erase_owner_removes_all_photos_including_parked(w: World):
    first, second = _two_cards(w)
    w.cards.set_photo(U1, first, _image((1, 1, 1)))
    w.cards.set_photo(U1, second, _image((2, 2, 2)))
    _merge(w, first, second)
    other = w.cards.register(U2, CardFields(name="남의 명함"))
    w.cards.set_photo(U2, other.id, _image())
    w.cards.erase_owner(U1)
    assert w.cards._photos.photo_id_of(U1, first) is None  # noqa: SLF001
    assert w.cards._photos.photo_id_of(U1, second) is None  # noqa: SLF001
    assert w.cards.photo_id(U2, other.id) is not None


# --- 주소(메모리 저장소, 개발 로그인) ---


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(Settings(environment="dev", database_url=None)))


HA = {"X-Dev-User": U1}
HB = {"X-Dev-User": U2}


def test_api_photo_round_trip(client: TestClient):
    card = client.post("/cards", json={"name": "김민수"}, headers=HA).json()
    assert card["photo_id"] is None
    assert client.get(f"/cards/{card['id']}/photo", headers=HA).status_code == 404

    res = client.put(f"/cards/{card['id']}/photo", content=_image(exif=True), headers={**HA, "Content-Type": "image/jpeg"})
    assert res.status_code == 200, res.text
    photo_id = res.json()["photo_id"]
    assert client.get(f"/cards/{card['id']}", headers=HA).json()["photo_id"] == photo_id
    assert [c["photo_id"] for c in client.get("/cards", headers=HA).json()] == [photo_id]

    got = client.get(f"/cards/{card['id']}/photo", headers=HA)
    assert got.status_code == 200 and got.headers["content-type"] == "image/jpeg"
    assert "no-store" in got.headers["cache-control"] and got.headers["x-content-type-options"] == "nosniff"
    assert SECRET_MAKE.encode() not in got.content
    assert got.headers["x-photo-id"] == photo_id and got.headers["etag"] == f'"{photo_id}"'

    assert client.get(f"/cards/{card['id']}/photo", headers=HB).status_code == 404  # 남의 명함
    assert client.put(f"/cards/{card['id']}/photo", content=_image(), headers=HB).status_code == 404

    assert client.delete(f"/cards/{card['id']}/photo", headers=HA).json() == {"photo_id": None}
    assert client.get(f"/cards/{card['id']}", headers=HA).json()["photo_id"] is None


def test_api_photo_upload_errors(client: TestClient):
    card = client.post("/cards", json={"name": "김민수"}, headers=HA).json()
    fake = client.put(f"/cards/{card['id']}/photo", content=b"hello", headers=HA)
    assert fake.status_code == 415 and fake.json()["error"]["code"] == "unsupported_photo"
    big = client.put(f"/cards/{card['id']}/photo", content=b"\xff\xd8\xff" + b"0" * (1024 * 1024), headers=HA)
    assert big.status_code == 413 and big.json()["error"]["code"] == "photo_too_large"
    missing = client.put("/cards/nope/photo", content=_image(), headers=HA)
    assert missing.status_code == 404


def test_api_exchange_gives_received_card_a_photo(client: TestClient):
    a = client.put("/me/card", json={"name": "김주인", "public_fields": list(DEFAULT_PUBLIC)}, headers=HA).json()
    client.put("/me/card", json={"name": "이요청"}, headers=HB)
    assert client.put("/me/card/photo", content=_image(), headers={**HA, "Content-Type": "image/png"}).status_code == 200
    req = client.post("/exchanges", json={"token": a["link_token"], "channel": "qr"}, headers=HB).json()
    assert client.post(f"/exchanges/{req['id']}/approve", json={}, headers=HA).status_code == 200
    received = next(c for c in client.get("/cards", headers=HB).json() if c["name"] == "김주인")
    assert received["photo_id"] is not None
    assert client.get(f"/cards/{received['id']}/photo", headers=HB).status_code == 200
    # 보낸 사람이 사진을 지우면 받은 명함의 사진도 사라진다
    client.delete("/me/card/photo", headers=HA)
    assert client.get(f"/cards/{received['id']}", headers=HB).json()["photo_id"] is None
