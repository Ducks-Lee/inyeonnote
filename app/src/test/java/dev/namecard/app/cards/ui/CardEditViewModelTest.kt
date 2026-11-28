package dev.namecard.app.cards.ui

import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardField
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.FieldProblem
import dev.namecard.app.cards.domain.NoteDraft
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

@OptIn(ExperimentalCoroutinesApi::class)
class CardEditViewModelTest {
    private val repo = FakeCardRepository()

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
        vm.changeFirstNote("가".repeat(9_000))
        assertNull(saved.get<Any>("form2"))
        vm.changeFirstNote("짧은 메모")
        assertEquals("짧은 메모", newCardViewModel(saved).state.value.firstNote)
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
        // 입력하던 직함은 남고, 양쪽이 다르게 고친 칸이 없으니 충돌 표시도 없다
        assertEquals("팀장", vm.state.value.form.title)
        assertTrue(vm.state.value.conflicts.isEmpty())
        vm.save()
        assertEquals(mapOf(CardField.TITLE to "팀장"), repo.updates.last().text)
        assertEquals(2, repo.updateVersions.last())
        assertEquals("다른 기기", repo.cards.getValue("c1").fields.company)
    }

    @Test
    fun reload_after_conflict_marks_fields_both_sides_changed() {
        repo.cards["c1"] = Card("c1", CardFields(name = "김민수", title = "과장", phones = listOf("010-1111-2222")), 1)
        val vm = CardEditViewModel("c1", repo)
        vm.change(CardField.TITLE, "팀장")
        vm.changePhone(0, "010-3333-4444")
        // 다른 기기가 직함과 전화번호, 홈페이지를 먼저 고쳤다
        repo.cards["c1"] = Card(
            "c1",
            CardFields(name = "김민수", title = "부장", phones = listOf("010-5555-6666"), website = "https://pc.example.com"),
            2,
        )
        vm.save()
        vm.reload()
        val s = vm.state.value
        assertEquals("팀장", s.form.title)
        assertEquals(listOf("010-3333-4444"), s.form.phones)
        assertEquals("https://pc.example.com", s.form.website)
        assertEquals(mapOf("title" to "부장", "phones" to "010-5555-6666"), s.conflicts)
        assertTrue(s.notice!!.contains("표시된 칸"))

        vm.change(CardField.TITLE, "부장") // 칸을 고치면 그 칸의 표시가 사라진다
        assertEquals(setOf("phones"), vm.state.value.conflicts.keys)
        vm.addPhone() // 빈 칸만 더한 것은 번호를 고친 것이 아니다
        assertEquals(setOf("phones"), vm.state.value.conflicts.keys)
        vm.removePhone(1)
        assertEquals(setOf("phones"), vm.state.value.conflicts.keys)
        vm.changePhone(0, "010-5555-6666")
        assertTrue(vm.state.value.conflicts.isEmpty())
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
        // 다시 불러와도 입력하던 회사 이름은 남는다(다른 곳에서는 회사를 고치지 않았으니 충돌 표시 없음)
        assertEquals("다라", vm.state.value.form.company)
        assertTrue(vm.state.value.conflicts.isEmpty())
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

    @Test
    fun first_note_is_sent_with_new_card_and_its_error_shown_next_to_it() {
        val saved = SavedStateHandle()
        val vm = newCardViewModel(saved)
        vm.change(CardField.NAME, "김민수")
        vm.changeFirstNote("  판교 세미나에서 만남  ")
        assertEquals("  판교 세미나에서 만남  ", newCardViewModel(saved).state.value.firstNote) // 앱이 정리돼도 남는다
        repo.nextError = CardError.Invalid(listOf(FieldProblem("notes[0]", null, "2000자를 넘을 수 없습니다")), "올바르지 않음")
        vm.save()
        assertEquals("2000자를 넘을 수 없습니다", vm.state.value.fieldErrors[FIRST_NOTE_ERROR_KEY])
        vm.save()
        assertEquals(listOf(NoteDraft("판교 세미나에서 만남")), repo.createNotes.last())
        assertEquals("c1", vm.state.value.savedId)
    }

    @Test
    fun too_long_first_note_is_not_sent() {
        val vm = newCardViewModel()
        vm.change(CardField.NAME, "김민수")
        vm.changeFirstNote("가".repeat(2001))
        vm.save()
        assertTrue(repo.createKeys.isEmpty())
        assertEquals("2000자를 넘을 수 없습니다", vm.state.value.fieldErrors["note"])
        vm.changeFirstNote("가".repeat(2000))
        vm.save()
        assertEquals(1, repo.createKeys.size)
    }

    @Test
    fun blank_first_note_is_not_sent_and_note_change_gets_new_key() {
        val vm = newCardViewModel()
        vm.change(CardField.NAME, "김민수")
        repo.nextError = CardError.Network(RuntimeException("끊김"))
        vm.save()
        vm.changeFirstNote("메모 추가") // 내용이 바뀌었으니 새 요청이다
        vm.save()
        assertEquals(listOf("key-1", "key-2"), repo.createKeys)
        assertEquals(listOf(emptyList(), listOf(NoteDraft("메모 추가"))), repo.createNotes)
    }

    @Test
    fun old_saved_form_with_memo_is_ignored() {
        // 예전 앱이 남긴 형식: 글자 항목 9칸(마지막이 메모) 뒤에 전화번호
        val saved = SavedStateHandle(mapOf("form" to arrayListOf("김민수", "", "", "", "", "", "", "판교 세미나", "010-1")))
        val form = newCardViewModel(saved).state.value.form
        assertEquals("", form.name)
        assertEquals(listOf(""), form.phones)
    }

    @Test
    fun new_card_asks_before_leaving_only_when_something_was_typed() {
        val vm = newCardViewModel()
        assertFalse(vm.state.value.hasUnsavedChanges)
        vm.changePhone(0, "   ")
        assertFalse(vm.state.value.hasUnsavedChanges) // 공백만 넣은 칸은 내용이 아니다
        vm.changeHandwritingNote("12/3 미팅")
        assertTrue(vm.state.value.hasUnsavedChanges)
        vm.changeHandwritingNote("")
        vm.change(CardField.NAME, "김민수")
        assertTrue(vm.state.value.hasUnsavedChanges)
        vm.save()
        assertFalse(vm.state.value.hasUnsavedChanges) // 저장한 뒤에는 묻지 않는다
    }

    @Test
    fun edited_card_asks_before_leaving_only_when_content_differs_from_loaded() {
        repo.cards["c1"] = Card("c1", CardFields(name = "김민수", phones = listOf("010-1111-2222")), 1)
        val vm = CardEditViewModel("c1", repo)
        assertFalse(vm.state.value.hasUnsavedChanges)
        vm.addPhone() // 빈 전화번호 칸을 더하기만 하면 바뀐 것이 없다
        assertFalse(vm.state.value.hasUnsavedChanges)
        vm.change(CardField.TITLE, "팀장")
        assertTrue(vm.state.value.hasUnsavedChanges)

        val gone = CardEditViewModel("없음", repo)
        assertFalse(gone.state.value.hasUnsavedChanges)
    }

    @Test
    fun typed_content_is_still_protected_during_reload_after_conflict() {
        val reloading = CardEditState(
            form = CardFields(name = "김민수", title = "팀장"),
            baseline = CardFields(name = "김민수"),
            loading = true,
            changedElsewhere = true,
        )
        assertTrue(reloading.hasUnsavedChanges)
        assertFalse(CardEditState(loading = true).hasUnsavedChanges) // 처음 불러오는 중에는 기준이 없어 묻지 않는다
    }
}
