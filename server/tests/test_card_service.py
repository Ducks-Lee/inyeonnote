"""응용 계층: 명함 흐름. 저장소는 가짜 구현으로 바꿔 끼운다."""

from datetime import UTC, datetime, timedelta

import pytest

from namecard_server.cards.application import CardService
from namecard_server.cards.domain import (
    MAX_NOTES,
    CardChangedConcurrently,
    CardFields,
    CardNotFound,
    CardValidationError,
    IdempotencyConflict,
    NoteChangedConcurrently,
    NoteDraft,
    NoteNotFound,
    NoteSource,
    ResultGone,
)
from namecard_server.cards.infra.memory import InMemoryCardRepository, InMemoryProcessedRequests


class FakeCards(InMemoryCardRepository):
    """응용 계층 시험용. 동작은 메모리 저장소와 같고, 시험마다 일부 메서드를 바꿔 끼운다."""


class FakeProcessed(InMemoryProcessedRequests):
    """응용 계층 시험용 처리 기록. 동작은 메모리 저장소와 같다."""


@pytest.fixture
def service():
    ids = iter(f"id-{i}" for i in range(1000))
    return CardService(
        FakeCards(),
        FakeProcessed(),
        clock=lambda: datetime(2026, 11, 28, tzinfo=UTC),
        new_id=lambda: next(ids),
    )


def test_register_and_get(service):
    card = service.register("u1", CardFields(name=" 홍길동 "), notes=(NoteDraft(" 11/28 판교 세미나 "),))
    assert card.id == "id-0"
    assert card.fields.name == "홍길동"
    assert [(n.text, n.source) for n in card.notes] == [("11/28 판교 세미나", NoteSource.TYPED)]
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


def test_replay_after_delete_says_gone(service):
    # 명함을 지우면 처리 기록의 사본도 비운다. 같은 번호로 다시 보내면 지운 명함 내용 대신 "이미 지움"으로 답한다
    first = service.register("u1", CardFields(name="홍길동"), idempotency_key="k1")
    service.add_note("u1", first.id, NoteDraft("메모"), idempotency_key="n1")
    service.delete("u1", first.id)
    with pytest.raises(ResultGone):
        service.register("u1", CardFields(name="홍길동"), idempotency_key="k1")
    with pytest.raises(ResultGone):
        service.add_note("u1", first.id, NoteDraft("메모"), idempotency_key="n1")
    assert service.list_mine("u1") == []


def test_replay_after_note_delete_says_gone(service):
    card = service.register("u1", CardFields(name="홍길동"), idempotency_key="k1")
    note = service.add_note("u1", card.id, NoteDraft("메모"), idempotency_key="n1")
    service.delete_note("u1", card.id, note.id)
    with pytest.raises(ResultGone):
        service.add_note("u1", card.id, NoteDraft("메모"), idempotency_key="n1")
    # 명함 등록 기록은 그대로다
    assert service.register("u1", CardFields(name="홍길동"), idempotency_key="k1") == card


def test_replay_after_deleting_initial_note_says_gone(service):
    # 처음 메모를 넣어 등록한 뒤 그 메모를 지우면, 같은 번호로 다시 보내도 지운 메모가 돌아오지 않는다
    card = service.register("u1", CardFields(name="홍길동"), idempotency_key="k1", notes=(NoteDraft("지울 메모"),))
    service.delete_note("u1", card.id, card.notes[0].id)
    with pytest.raises(ResultGone):
        service.register("u1", CardFields(name="홍길동"), idempotency_key="k1", notes=(NoteDraft("지울 메모"),))


def test_other_users_records_are_not_forgotten(service):
    mine = service.register("u1", CardFields(name="홍길동"), idempotency_key="k1")
    service.register("u2", CardFields(name="홍길동"), idempotency_key="k1")
    service._processed.forget_card("u2", mine.id)  # 남의 번호로는 내 기록을 비우지 못한다
    assert service.register("u1", CardFields(name="홍길동"), idempotency_key="k1") == mine


def test_purge_old_requests_keeps_last_24_hours():
    now = [datetime(2026, 11, 28, tzinfo=UTC)]
    processed = FakeProcessed(clock=lambda: now[0])
    service = CardService(FakeCards(), processed, clock=lambda: now[0])
    old = service.register("u1", CardFields(name="a"), idempotency_key="old")
    now[0] += timedelta(hours=23)
    service.register("u1", CardFields(name="b"), idempotency_key="new")
    now[0] += timedelta(hours=1, seconds=1)  # old는 24시간 1초, new는 1시간 1초 지남
    assert service.purge_old_requests() == 1
    assert processed.find("u1", "old") is None
    assert processed.find("u1", "new") is not None
    # 기록을 지운 뒤 같은 번호로 오면 새 요청으로 처리한다(24시간이 지나면 다시 보내지 않는다고 본다)
    assert service.register("u1", CardFields(name="a"), idempotency_key="old").id != old.id


class FailingCards(FakeCards):
    def add(self, card):
        raise RuntimeError("저장 실패")


def test_failed_save_leaves_no_record():
    processed = FakeProcessed()
    with pytest.raises(RuntimeError):
        CardService(FailingCards(), processed).register("u1", CardFields(name="a"), idempotency_key="k1")
    assert processed.find("u1", "k1") is None
    # 다시 보내면 정상 처리된다
    card = CardService(FakeCards(), processed).register("u1", CardFields(name="a"), idempotency_key="k1")
    assert card.fields.name == "a"


def test_update_detects_concurrent_change(service):
    card = service.register("u1", CardFields(name="홍길동"))
    stale_reads = service._cards
    original_get = stale_reads.get
    # 수정 요청이 읽은 직후 다른 요청이 먼저 고친 상황을 흉내 낸다
    def get_then_someone_edits(card_id, *, owner_id):
        found = original_get(card_id, owner_id=owner_id)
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
    def get_then_someone_deletes(card_id, *, owner_id):
        found = original_get(card_id, owner_id=owner_id)
        repo.get = original_get
        repo.delete(card_id, owner_id="u1")
        return found
    repo.get = get_then_someone_deletes
    with pytest.raises(CardNotFound):
        service.update("u1", card.id, {"title": "팀장"}, expected_version=1)
    assert repo.get(card.id, owner_id="u1") is None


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


# --- 메모 ---


def test_register_with_handwriting_and_typed_notes(service):
    card = service.register(
        "u1",
        CardFields(name="홍길동"),
        notes=(NoteDraft("펜 글씨: 다음 주 화요일 미팅", NoteSource.HANDWRITING), NoteDraft("내가 덧붙임")),
    )
    assert [n.source for n in card.notes] == [NoteSource.HANDWRITING, NoteSource.TYPED]
    assert all(n.card_id == card.id and n.owner_id == "u1" for n in card.notes)


def test_register_rejects_invalid_notes(service):
    with pytest.raises(CardValidationError) as info:
        service.register("u1", CardFields(name="홍길동"), notes=(NoteDraft(""),))
    assert [e.field for e in info.value.errors] == ["notes[0]"]
    assert service.list_mine("u1") == []


def test_add_update_delete_note(service):
    card = service.register("u1", CardFields(name="홍길동"))
    note = service.add_note("u1", card.id, NoteDraft(" 첫 메모 "))
    assert note.text == "첫 메모" and note.version == 1
    second = service.add_note("u1", card.id, NoteDraft("둘째 메모"))
    assert [n.id for n in service.get("u1", card.id).notes] == [note.id, second.id]

    edited = service.update_note("u1", card.id, note.id, "고친 메모", expected_version=1)
    assert edited.text == "고친 메모" and edited.version == 2

    service.delete_note("u1", card.id, note.id)
    assert [n.id for n in service.get("u1", card.id).notes] == [second.id]


def test_note_changes_do_not_bump_card_version(service):
    card = service.register("u1", CardFields(name="홍길동"))
    note = service.add_note("u1", card.id, NoteDraft("메모"))
    service.update_note("u1", card.id, note.id, "고침", expected_version=1)
    assert service.get("u1", card.id).version == card.version
    # 메모를 고친 뒤에도 명함 항목 수정은 처음 판 번호로 통과한다
    assert service.update("u1", card.id, {"title": "팀장"}, expected_version=card.version).version == 2


def test_note_stale_version_is_rejected(service):
    card = service.register("u1", CardFields(name="홍길동"))
    note = service.add_note("u1", card.id, NoteDraft("메모"))
    service.update_note("u1", card.id, note.id, "먼저 고침", expected_version=1)
    with pytest.raises(NoteChangedConcurrently):
        service.update_note("u1", card.id, note.id, "뒤늦게 고침", expected_version=1)
    assert service.get("u1", card.id).notes[0].text == "먼저 고침"


def test_note_of_other_user_or_other_card_is_not_found(service):
    card = service.register("u1", CardFields(name="홍길동"))
    other_card = service.register("u1", CardFields(name="다른 명함"))
    note = service.add_note("u1", card.id, NoteDraft("메모"))
    with pytest.raises(CardNotFound):
        service.add_note("u2", card.id, NoteDraft("남의 명함"))
    with pytest.raises(CardNotFound):
        service.update_note("u2", card.id, note.id, "x", expected_version=1)
    with pytest.raises(NoteNotFound):
        service.update_note("u1", other_card.id, note.id, "x", expected_version=1)
    with pytest.raises(NoteNotFound):
        service.delete_note("u1", other_card.id, note.id)
    with pytest.raises(NoteNotFound):
        service.delete_note("u1", card.id, "없는-메모")


def test_note_count_is_limited(service):
    card = service.register("u1", CardFields(name="홍길동"), notes=tuple(NoteDraft(f"메모{i}") for i in range(MAX_NOTES)))
    with pytest.raises(CardValidationError) as info:
        service.add_note("u1", card.id, NoteDraft("하나 더"))
    assert [e.field for e in info.value.errors] == ["notes"]


def test_add_note_replay_returns_first_note(service):
    card = service.register("u1", CardFields(name="홍길동"))
    first = service.add_note("u1", card.id, NoteDraft("메모"), idempotency_key="n1")
    again = service.add_note("u1", card.id, NoteDraft("메모"), idempotency_key="n1")
    assert again == first
    assert len(service.get("u1", card.id).notes) == 1


def test_add_note_replay_with_different_content_or_kind_conflicts(service):
    card = service.register("u1", CardFields(name="홍길동"), idempotency_key="k1")
    service.add_note("u1", card.id, NoteDraft("메모"), idempotency_key="n1")
    with pytest.raises(IdempotencyConflict):
        service.add_note("u1", card.id, NoteDraft("다른 메모"), idempotency_key="n1")
    # 명함 등록에 쓴 번호를 메모 추가에 다시 쓰면 다른 요청으로 본다
    with pytest.raises(IdempotencyConflict):
        service.add_note("u1", card.id, NoteDraft("메모"), idempotency_key="k1")
    assert len(service.get("u1", card.id).notes) == 1


def test_add_note_replay_works_when_card_is_full(service):
    card = service.register("u1", CardFields(name="홍길동"), notes=tuple(NoteDraft(f"메모{i}") for i in range(MAX_NOTES - 1)))
    last = service.add_note("u1", card.id, NoteDraft("마지막"), idempotency_key="n1")
    # 응답을 못 받아 다시 보내도 개수 상한 오류가 아니라 처음 결과가 온다
    assert service.add_note("u1", card.id, NoteDraft("마지막"), idempotency_key="n1") == last


def test_deleting_card_removes_its_notes(service):
    card = service.register("u1", CardFields(name="홍길동"), notes=(NoteDraft("메모"),))
    note_id = card.notes[0].id
    service.delete("u1", card.id)
    assert service._cards.get_note(note_id, owner_id="u1") is None


def test_update_note_after_concurrent_delete_is_not_found(service):
    card = service.register("u1", CardFields(name="홍길동"))
    note = service.add_note("u1", card.id, NoteDraft("메모"))
    repo = service._cards
    original = repo.get_note

    def get_then_someone_deletes(note_id, *, owner_id):
        found = original(note_id, owner_id=owner_id)
        repo.get_note = original
        repo.delete_note(note_id, owner_id=owner_id, card_id=card.id)
        return found

    repo.get_note = get_then_someone_deletes
    with pytest.raises(NoteNotFound):
        service.update_note("u1", card.id, note.id, "고침", expected_version=1)
    assert repo.get_note(note.id, owner_id="u1") is None


def test_concurrent_replay_on_full_card_returns_first_note(service):
    # 같은 번호의 두 요청이 동시에 처음 확인을 통과하고, 앞 요청이 50번째 메모를 붙인 상황
    card = service.register("u1", CardFields(name="홍길동"), notes=tuple(NoteDraft(f"메모{i}") for i in range(MAX_NOTES - 1)))
    first = service.add_note("u1", card.id, NoteDraft("마지막"), idempotency_key="n1")
    real_find = service._processed.find
    calls = []

    def find_missing_once(owner_id, key):
        calls.append(key)
        return None if len(calls) == 1 else real_find(owner_id, key)

    service._processed.find = find_missing_once
    assert service.add_note("u1", card.id, NoteDraft("마지막"), idempotency_key="n1") == first
    assert len(calls) == 2


def test_initial_notes_keep_sent_order(service):
    drafts = tuple(NoteDraft(f"메모{i}") for i in range(12))  # 번호가 id-10, id-2처럼 글자 순서와 달라지는 개수
    card = service.register("u1", CardFields(name="홍길동"), notes=drafts)
    assert [n.text for n in card.notes] == [d.text for d in drafts]
    assert [n.text for n in service.get("u1", card.id).notes] == [d.text for d in drafts]
