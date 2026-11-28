"""응용 계층: 명함 흐름. 저장소는 가짜 구현으로 바꿔 끼운다."""

from datetime import UTC, datetime

import pytest

from namecard_server.cards.application import CardService
from namecard_server.cards.domain import (
    Card,
    CardChangedConcurrently,
    CardFields,
    CardNotFound,
    CardValidationError,
    IdempotencyConflict,
    ProcessedRequest,
)


class FakeCards:
    def __init__(self):
        self.items: dict[str, Card] = {}

    def add(self, card):
        self.items[card.id] = card

    def get(self, card_id):
        return self.items.get(card_id)

    def list_by_owner(self, owner_id):
        return [c for c in self.items.values() if c.owner_id == owner_id]

    def update_if_version(self, card, expected_version):
        current = self.items.get(card.id)
        if current is None or current.version != expected_version:
            return False
        self.items[card.id] = card
        return True

    def delete(self, card_id):
        self.items.pop(card_id, None)


class FakeProcessed:
    def __init__(self):
        self.items: dict[tuple[str, str], ProcessedRequest] = {}

    def save_if_absent(self, owner_id, key, request):
        earlier = self.items.get((owner_id, key))
        if earlier is None:
            self.items[(owner_id, key)] = request
        return earlier


@pytest.fixture
def service():
    ids = iter(f"card-{i}" for i in range(100))
    return CardService(
        FakeCards(),
        FakeProcessed(),
        clock=lambda: datetime(2026, 11, 28, tzinfo=UTC),
        new_id=lambda: next(ids),
    )


def test_register_and_get(service):
    card = service.register("u1", CardFields(name=" 홍길동 ", memo="11/28 판교 세미나"))
    assert card.id == "card-0"
    assert card.fields.name == "홍길동"
    assert service.get("u1", card.id) == card


def test_register_rejects_invalid(service):
    with pytest.raises(CardValidationError):
        service.register("u1", CardFields())


def test_other_user_cannot_see_update_or_delete(service):
    card = service.register("u1", CardFields(name="홍길동"))
    with pytest.raises(CardNotFound):
        service.get("u2", card.id)
    with pytest.raises(CardNotFound):
        service.update("u2", card.id, {"name": "바꿈"}, expected_version=card.version)
    with pytest.raises(CardNotFound):
        service.delete("u2", card.id)
    assert service.get("u1", card.id).fields.name == "홍길동"


def test_list_only_mine(service):
    service.register("u1", CardFields(name="a"))
    service.register("u2", CardFields(name="b"))
    assert [c.fields.name for c in service.list_mine("u1")] == ["a"]


def test_update_changes_only_given_fields(service):
    card = service.register("u1", CardFields(name="홍길동", company="가나다"))
    updated = service.update("u1", card.id, {"phones": ["010-1234-5678"]}, expected_version=1)
    assert updated.fields.company == "가나다"
    assert updated.fields.phones == ("010-1234-5678",)


def test_update_validates(service):
    card = service.register("u1", CardFields(name="홍길동"))
    with pytest.raises(CardValidationError):
        service.update("u1", card.id, {"name": "", "company": ""}, expected_version=1)


def test_delete(service):
    card = service.register("u1", CardFields(name="홍길동"))
    service.delete("u1", card.id)
    with pytest.raises(CardNotFound):
        service.get("u1", card.id)


def test_same_idempotency_key_returns_first_card(service):
    first = service.register("u1", CardFields(name="홍길동"), idempotency_key="k1")
    again = service.register("u1", CardFields(name="홍길동"), idempotency_key="k1")
    assert again == first
    assert len(service.list_mine("u1")) == 1


def test_same_key_with_different_body_conflicts(service):
    service.register("u1", CardFields(name="홍길동"), idempotency_key="k1")
    with pytest.raises(IdempotencyConflict):
        service.register("u1", CardFields(name="다른 사람"), idempotency_key="k1")


def test_idempotency_key_is_per_user(service):
    a = service.register("u1", CardFields(name="홍길동"), idempotency_key="k1")
    b = service.register("u2", CardFields(name="홍길동"), idempotency_key="k1")
    assert a.id != b.id


def test_replay_returns_first_result_even_after_edit(service):
    first = service.register("u1", CardFields(name="홍길동"), idempotency_key="k1")
    service.update("u1", first.id, {"title": "팀장"}, expected_version=1)
    again = service.register("u1", CardFields(name="홍길동"), idempotency_key="k1")
    assert again == first


def test_replay_works_after_delete(service):
    first = service.register("u1", CardFields(name="홍길동"), idempotency_key="k1")
    service.delete("u1", first.id)
    assert service.register("u1", CardFields(name="홍길동"), idempotency_key="k1") == first
    assert service.list_mine("u1") == []


class FailingCards(FakeCards):
    def add(self, card):
        raise RuntimeError("저장 실패")


def test_failed_save_leaves_no_record():
    processed = FakeProcessed()
    with pytest.raises(RuntimeError):
        CardService(FailingCards(), processed).register("u1", CardFields(name="a"), idempotency_key="k1")
    assert processed.items == {}
    # 다시 보내면 정상 처리된다
    card = CardService(FakeCards(), processed).register("u1", CardFields(name="a"), idempotency_key="k1")
    assert card.fields.name == "a"


def test_update_detects_concurrent_change(service):
    card = service.register("u1", CardFields(name="홍길동"))
    stale_reads = service._cards
    original_get = stale_reads.get
    # 수정 요청이 읽은 직후 다른 요청이 먼저 고친 상황을 흉내 낸다
    def get_then_someone_edits(card_id):
        found = original_get(card_id)
        stale_reads.get = original_get
        service.update("u1", card_id, {"company": "다른 요청"}, expected_version=1)
        return found
    stale_reads.get = get_then_someone_edits
    with pytest.raises(CardChangedConcurrently):
        service.update("u1", card.id, {"title": "팀장"}, expected_version=1)
    assert service.get("u1", card.id).fields.company == "다른 요청"


def test_update_after_concurrent_delete_does_not_revive(service):
    card = service.register("u1", CardFields(name="홍길동"))
    repo = service._cards
    original_get = repo.get
    def get_then_someone_deletes(card_id):
        found = original_get(card_id)
        repo.get = original_get
        repo.delete(card_id)
        return found
    repo.get = get_then_someone_deletes
    with pytest.raises(CardNotFound):
        service.update("u1", card.id, {"title": "팀장"}, expected_version=1)
    assert repo.get(card.id) is None


def test_update_increments_version(service):
    card = service.register("u1", CardFields(name="홍길동"))
    assert service.update("u1", card.id, {"title": "팀장"}, expected_version=1).version == card.version + 1


def test_update_with_stale_version_is_rejected(service):
    card = service.register("u1", CardFields(name="홍길동"))
    service.update("u1", card.id, {"company": "먼저 고침"}, expected_version=1)
    # 판 번호 1을 보고 있던 쪽이 뒤늦게 고치려 한다
    with pytest.raises(CardChangedConcurrently):
        service.update("u1", card.id, {"title": "팀장"}, expected_version=1)
    kept = service.get("u1", card.id)
    assert kept.fields.company == "먼저 고침"
    assert kept.fields.title == ""
    assert kept.version == 2


def test_stale_version_on_others_card_is_not_found(service):
    card = service.register("u1", CardFields(name="홍길동"))
    with pytest.raises(CardNotFound):
        service.update("u2", card.id, {"title": "팀장"}, expected_version=99)
