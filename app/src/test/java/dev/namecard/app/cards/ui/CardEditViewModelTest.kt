package dev.namecard.app.cards.ui

import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardChanges
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardField
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.FieldProblem
import androidx.lifecycle.SavedStateHandle
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/** 가짜 저장소: 다음에 던질 오류를 정해 두고, 받은 요청을 기록한다. */
private class FakeRepository : CardRepository {
    val cards = mutableMapOf<String, Card>()
    val createKeys = mutableListOf<String>()
    val updates = mutableListOf<CardChanges>()
    var nextError: CardError? = null

    private fun failIfSet() {
        nextError?.let { nextError = null; throw it }
    }

    override suspend fun list() = cards.values.toList().also { failIfSet() }
    override suspend fun get(id: String): Card { failIfSet(); return cards[id] ?: throw CardError.NotFound("없음") }
    override suspend fun create(fields: CardFields, requestKey: String): Card {
        createKeys += requestKey
        failIfSet()
        return Card("c${cards.size + 1}", fields, 1).also { cards[it.id] = it }
    }
    val updateVersions = mutableListOf<Int>()
    override suspend fun update(id: String, changes: CardChanges, expectedVersion: Int): Card {
        updates += changes
        updateVersions += expectedVersion
        failIfSet()
        val old = cards.getValue(id)
        if (old.version != expectedVersion) throw CardError.ChangedElsewhere("먼저 고침")
        var f = old.fields
        changes.text.forEach { (k, v) -> f = f.with(k, v) }
        changes.phones?.let { f = f.copy(phones = it) }
        return old.copy(fields = f, version = old.version + 1).also { cards[id] = it }
    }
    override suspend fun delete(id: String) { failIfSet(); cards.remove(id) }
}

@OptIn(ExperimentalCoroutinesApi::class)
class CardEditViewModelTest {
    private val repo = FakeRepository()

    @Before fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())
    @After fun tearDown() = Dispatchers.resetMain()

    private var keyCount = 0
    private fun newCardViewModel(saved: SavedStateHandle = SavedStateHandle()): CardEditViewModel =
        CardEditViewModel(null, repo, saved) { "key-${++keyCount}" }

    @Test
    fun request_key_and_form_survive_process_restart() {
        val saved = SavedStateHandle()
        val first = newCardViewModel(saved)
        first.change(CardField.NAME, "김민수")
        first.changePhone(0, "010-1234-5678")
        repo.nextError = CardError.Network(RuntimeException("끊김"))
        first.save()
        // 앱이 정리됐다가 같은 저장 상태로 다시 뜬 상황
        val restored = newCardViewModel(saved)
        assertEquals("김민수", restored.state.value.form.name)
        assertEquals(listOf("010-1234-5678"), restored.state.value.form.phones)
        restored.save()
        assertEquals(listOf("key-1", "key-1"), repo.createKeys)
        assertEquals("c1", restored.state.value.savedId)
    }

    @Test
    fun no_second_create_after_success_or_when_card_is_gone() {
        val vm = newCardViewModel()
        vm.change(CardField.NAME, "김민수")
        vm.save()
        vm.save() // 화면이 닫히기 전에 한 번 더 눌러도 다시 보내지 않는다
        assertEquals(listOf("key-1"), repo.createKeys)

        val gone = CardEditViewModel("없음", repo)
        assertTrue(gone.state.value.gone)
        gone.save() // 불러오지 못한 명함은 저장하지 않는다(예외 없이 무시)
        assertTrue(repo.updates.isEmpty())
    }

    @Test
    fun oversized_draft_is_not_kept_in_saved_state() {
        val saved = SavedStateHandle()
        val vm = newCardViewModel(saved)
        vm.change(CardField.MEMO, "가".repeat(9_000))
        assertNull(saved.get<Any>("form"))
        vm.change(CardField.MEMO, "짧은 메모")
        assertEquals("짧은 메모", newCardViewModel(saved).state.value.form.memo)
    }

    @Test
    fun saved_form_is_cleared_after_successful_create() {
        val saved = SavedStateHandle()
        val vm = newCardViewModel(saved)
        vm.change(CardField.NAME, "김민수")
        vm.save()
        assertEquals("", newCardViewModel(saved).state.value.form.name)
    }

    @Test
    fun edit_sends_last_seen_version() {
        repo.cards["c1"] = Card("c1", CardFields(name = "김민수"), 3)
        val vm = CardEditViewModel("c1", repo)
        vm.change(CardField.TITLE, "팀장")
        vm.save()
        assertEquals(listOf(3), repo.updateVersions)
        assertEquals("c1", vm.state.value.savedId)
    }

    @Test
    fun edit_on_stale_version_shows_conflict() {
        repo.cards["c1"] = Card("c1", CardFields(name = "김민수"), 1)
        val vm = CardEditViewModel("c1", repo)
        // 화면이 불러온 뒤 다른 기기가 먼저 고쳤다
        repo.cards["c1"] = Card("c1", CardFields(name = "김민수", company = "다른 기기"), 2)
        vm.change(CardField.TITLE, "팀장")
        vm.save()
        assertTrue(vm.state.value.changedElsewhere)
        assertEquals("", repo.cards.getValue("c1").fields.title)
        vm.reload()
        assertEquals("다른 기기", vm.state.value.form.company)
        assertFalse(vm.state.value.changedElsewhere)
    }

    @Test
    fun retry_after_network_failure_reuses_request_key() {
        val vm = newCardViewModel()
        vm.change(CardField.NAME, "김민수")
        repo.nextError = CardError.Network(RuntimeException("끊김"))
        vm.save()
        assertEquals("서버에 연결하지 못했습니다", vm.state.value.message)
        vm.save()
        assertEquals(listOf("key-1", "key-1"), repo.createKeys)
        assertEquals("c1", vm.state.value.savedId)
    }

    @Test
    fun changed_content_gets_new_request_key() {
        val vm = newCardViewModel()
        vm.change(CardField.NAME, "김민수")
        repo.nextError = CardError.Network(RuntimeException("끊김"))
        vm.save()
        vm.change(CardField.NAME, "김민지")
        vm.save()
        assertEquals(listOf("key-1", "key-2"), repo.createKeys)
    }

    @Test
    fun validation_errors_are_shown_next_to_fields_including_phone_index() {
        val vm = newCardViewModel()
        vm.change(CardField.NAME, "김민수")
        vm.changePhone(0, "")
        vm.addPhone()
        vm.changePhone(1, "abc")
        repo.nextError = CardError.Invalid(
            listOf(FieldProblem("email", null, "이메일 모양이 아닙니다"), FieldProblem("phones", 0, "전화번호 모양이 아닙니다")),
            "명함 내용이 올바르지 않습니다",
        )
        vm.save()
        val s = vm.state.value
        // 빈 전화번호 칸은 정리되어 "abc"가 0번이 된다(서버가 알려 주는 순번과 같다)
        assertEquals(listOf("abc"), s.form.phones)
        assertEquals("전화번호 모양이 아닙니다", s.fieldErrors[phoneErrorKey(0)])
        assertEquals("이메일 모양이 아닙니다", s.fieldErrors["email"])
        assertNull(s.savedId)
    }

    @Test
    fun edit_sends_only_changed_fields_and_conflict_blocks_until_reload() {
        repo.cards["c1"] = Card("c1", CardFields(name = "김민수", company = "가나"), 1)
        val vm = CardEditViewModel("c1", repo)
        assertEquals("김민수", vm.state.value.form.name)

        vm.change(CardField.COMPANY, "다라")
        repo.nextError = CardError.ChangedElsewhere("다른 곳에서 먼저 고쳤습니다")
        vm.save()
        assertTrue(vm.state.value.changedElsewhere)
        assertEquals(mapOf(CardField.COMPANY to "다라"), repo.updates.single().text)

        vm.save() // 다시 불러오기 전에는 저장하지 않는다
        assertEquals(1, repo.updates.size)

        vm.reload()
        assertFalse(vm.state.value.changedElsewhere)
        assertEquals("가나", vm.state.value.form.company)
    }

    @Test
    fun failed_load_blocks_saving_until_retry() {
        repo.cards["c1"] = Card("c1", CardFields(name = "김민수", company = "가나"), 1)
        repo.nextError = CardError.Network(RuntimeException())
        val vm = CardEditViewModel("c1", repo)
        assertTrue(vm.state.value.loadFailed)
        vm.change(CardField.COMPANY, "다라")
        vm.save() // 불러오지 못했으면 저장하지 않는다(빈 기준으로 비교해 덮어쓰는 것을 막음)
        assertTrue(repo.updates.isEmpty())
        assertNull(vm.state.value.savedId)
        vm.reload()
        assertFalse(vm.state.value.loadFailed)
        assertEquals("가나", vm.state.value.form.company)
    }

    @Test
    fun reload_after_card_deleted_elsewhere_marks_gone() {
        repo.cards["c1"] = Card("c1", CardFields(name = "김민수"), 1)
        val vm = CardEditViewModel("c1", repo)
        repo.nextError = CardError.ChangedElsewhere("먼저 고침")
        vm.change(CardField.NAME, "김민지")
        vm.save()
        repo.cards.clear()
        vm.reload()
        assertTrue(vm.state.value.gone)
    }

    @Test
    fun list_shows_error_then_cards_after_retry() {
        val vm = CardListViewModel(repo)
        repo.nextError = CardError.Network(RuntimeException())
        vm.refresh()
        assertEquals("서버에 연결하지 못했습니다", vm.state.value.error)
        repo.cards["c1"] = Card("c1", CardFields(name = "김민수"), 1)
        vm.refresh()
        assertNull(vm.state.value.error)
        assertEquals(1, vm.state.value.cards.size)
    }
}
