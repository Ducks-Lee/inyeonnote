package dev.namecard.app.cards.ui

import androidx.lifecycle.SavedStateHandle
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.FieldProblem
import dev.namecard.app.cards.domain.NoteDraft
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class CardDetailViewModelTest {
    private val repo = FakeCardRepository()
    private var keyCount = 0

    @Before fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())
    @After fun tearDown() = Dispatchers.resetMain()

    private suspend fun detailWithCard(vararg notes: String): CardDetailViewModel {
        repo.create(CardFields(name = "김민수"), notes.map { NoteDraft(it) }, "setup")
        return CardDetailViewModel("c1", repo) { "note-key-${++keyCount}" }.also { it.refresh() }
    }

    private fun texts(vm: CardDetailViewModel) = vm.state.value.card!!.notes.map { it.text }

    @Test
    fun text_received_from_another_app_opens_add_note_dialog_and_saves_only_on_tap() = runTest {
        repo.create(CardFields(name = "김민수"), emptyList(), "setup")
        val vm = CardDetailViewModel("c1", repo, newKey = { "note-key-${++keyCount}" }, incomingNote = "노트 앱에서 받은 글")
        vm.refresh()
        val editor = vm.state.value.editor
        assertNotNull(editor)
        assertNull(editor!!.noteId)
        assertEquals("노트 앱에서 받은 글", editor.text)
        assertEquals(emptyList<String>(), texts(vm)) // 사용자가 저장을 누르기 전에는 붙이지 않는다

        vm.saveNote()
        assertEquals(listOf("노트 앱에서 받은 글"), texts(vm))
        assertNull(vm.state.value.editor)
    }

    @Test
    fun received_text_survives_app_restart_until_saved_or_cancelled() = runTest {
        repo.create(CardFields(name = "김민수"), emptyList(), "setup")
        val saved = SavedStateHandle()
        CardDetailViewModel("c1", repo, incomingNote = "받은 글", savedState = saved)
        // 앱이 꺼졌다 되살아남: 받은 글은 다시 넘어오지 않고 저장 상태에서 꺼낸다
        val restored = CardDetailViewModel("c1", repo, savedState = saved)
        assertEquals("받은 글", restored.state.value.editor?.text)

        restored.cancelNote()
        assertNull(CardDetailViewModel("c1", repo, savedState = saved).state.value.editor)
    }

    @Test
    fun saving_received_text_before_card_loaded_still_shows_the_note() = runTest {
        repo.create(CardFields(name = "김민수"), emptyList(), "setup")
        val saved = SavedStateHandle()
        val vm = CardDetailViewModel("c1", repo, incomingNote = "받은 글", savedState = saved)
        vm.saveNote() // 명함을 불러오기 전
        assertEquals(listOf("받은 글"), texts(vm))
        assertNull(CardDetailViewModel("c1", repo, savedState = saved).state.value.editor) // 다시 열리지 않는다
    }

    @Test
    fun add_note_retries_with_same_key_and_next_note_gets_new_key() = runTest {
        val vm = detailWithCard("첫 메모")
        vm.startAddNote()
        vm.changeNoteText("  둘째 메모  ")
        repo.nextError = CardError.Network(RuntimeException("끊김"))
        vm.saveNote()
        assertNotNull(vm.state.value.editor?.error) // 창은 열린 채 오류를 보여 준다
        vm.saveNote()
        assertNull(vm.state.value.editor)
        assertEquals(listOf("첫 메모", "둘째 메모"), texts(vm))

        // 같은 내용을 일부러 한 번 더 붙이면 새 요청이다
        vm.startAddNote()
        vm.changeNoteText("둘째 메모")
        vm.saveNote()
        assertEquals(listOf("note-key-1", "note-key-1", "note-key-2"), repo.noteKeys)
        assertEquals(3, texts(vm).size)
    }

    @Test
    fun edit_note_sends_version_and_conflict_keeps_text_with_latest_version() = runTest {
        val vm = detailWithCard("첫 메모")
        val note = vm.state.value.card!!.notes.single()
        vm.startEditNote(note)
        vm.changeNoteText("내가 고친 메모")
        repo.editNoteElsewhere("c1", note.id, "다른 기기에서 고침")
        vm.saveNote()

        val editor = vm.state.value.editor!!
        assertEquals("내가 고친 메모", editor.text) // 입력하던 내용은 남긴다
        assertEquals(2, editor.version) // 최신 판 번호로 바뀌어 다시 저장할 수 있다
        assertNotNull(editor.error)
        assertEquals("다른 기기에서 고침", editor.latestText) // 창 안에서 최신 내용을 보여 준다
        assertEquals(listOf("다른 기기에서 고침"), texts(vm)) // 목록에는 최신 내용

        vm.saveNote()
        assertNull(vm.state.value.editor)
        assertEquals(listOf("내가 고친 메모"), texts(vm))
        assertEquals(listOf(1, 2), repo.noteUpdateVersions)
    }

    @Test
    fun invalid_note_shows_server_message_in_editor() = runTest {
        val vm = detailWithCard()
        vm.startAddNote()
        vm.changeNoteText("메모")
        repo.nextError = CardError.Invalid(listOf(FieldProblem("notes", null, "메모는 50개까지입니다")), "올바르지 않음")
        vm.saveNote()
        assertEquals("메모는 50개까지입니다", vm.state.value.editor?.error)
    }

    @Test
    fun delete_note_removes_it_and_missing_note_refreshes() = runTest {
        val vm = detailWithCard("하나", "둘")
        val first = vm.state.value.card!!.notes.first()
        vm.deleteNote(first.id)
        assertEquals(listOf("둘"), texts(vm))
        vm.deleteNote(first.id) // 이미 지워진 메모: 오류 대신 최신 목록
        assertEquals(listOf("둘"), texts(vm))
        assertEquals(1, repo.cards.getValue("c1").notes.size)
    }

    @Test
    fun note_on_deleted_card_closes_editor_with_message() = runTest {
        val vm = detailWithCard()
        vm.startAddNote()
        vm.changeNoteText("메모")
        repo.cards.remove("c1")
        vm.saveNote()
        assertNull(vm.state.value.editor)
        assertNotNull(vm.state.value.noteMessage)
    }

    @Test
    fun late_reload_does_not_close_a_newly_opened_add_dialog() = runTest {
        val gate = CompletableDeferred<Unit>()
        val vm = detailWithCard("첫 메모")
        val note = vm.state.value.card!!.notes.single()
        vm.startEditNote(note)
        vm.changeNoteText("내가 고침")
        repo.editNoteElsewhere("c1", note.id, "다른 기기")
        repo.beforeGet = { gate.await() } // 충돌 뒤 다시 불러오기를 잠시 붙잡는다
        vm.saveNote()
        vm.cancelNote()
        vm.startAddNote()
        vm.changeNoteText("새 메모 입력 중")
        gate.complete(Unit)
        assertEquals("새 메모 입력 중", vm.state.value.editor?.text)
        assertNull(vm.state.value.editor?.noteId)
        assertEquals(listOf("다른 기기"), texts(vm))
    }
}
