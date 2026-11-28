package dev.namecard.app.cards.ui

import androidx.lifecycle.SavedStateHandle
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardField
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.CardScanner
import dev.namecard.app.cards.domain.FieldProblem
import dev.namecard.app.cards.domain.NoteDraft
import dev.namecard.app.cards.domain.NoteSource
import dev.namecard.app.cards.domain.ScanImageReader
import dev.namecard.app.cards.domain.ScannedCard
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class CardScanViewModelTest {
    private val repo = FakeCardRepository()

    private class FakeScanner : CardScanner {
        val sent = mutableListOf<ByteArray>()
        var nextError: CardError? = null
        var unexpected: RuntimeException? = null
        var gate: CompletableDeferred<Unit>? = null
        var result = ScannedCard(
            "s1",
            CardFields(name = "김민수", company = "한빛물산", phones = listOf("010-0345-6789")),
            handwriting = "11/20 코엑스\n견적 요청",
            other = "F. 02-055-1235",
            reused = false,
        )

        override suspend fun scan(jpeg: ByteArray): ScannedCard {
            sent += jpeg
            gate?.await()
            nextError?.let { nextError = null; throw it }
            unexpected?.let { unexpected = null; throw it }
            return result
        }
    }

    private class FakeReader : ScanImageReader {
        var fail = false
        override suspend fun read(uri: String): ByteArray {
            if (fail) throw IllegalArgumentException("못 읽음")
            return "jpeg:$uri".toByteArray()
        }
    }

    private val scanner = FakeScanner()
    private val reader = FakeReader()

    @Before fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())
    @After fun tearDown() = Dispatchers.resetMain()

    private fun newCard(saved: SavedStateHandle = SavedStateHandle()) =
        CardEditViewModel(null, repo, saved, scanner, reader) { "key" }

    @Test
    fun scan_fills_form_and_notes_then_save_sends_handwriting_note() {
        val vm = newCard()
        vm.changeFirstNote("내 메모")
        vm.scan("content://photo/1")
        val state = vm.state.value
        assertFalse(state.scanning)
        assertEquals("김민수", state.form.name)
        assertEquals(listOf("010-0345-6789"), state.form.phones)
        assertEquals("11/20 코엑스\n견적 요청", state.handwritingNote)
        assertEquals("내 메모\nF. 02-055-1235", state.firstNote)
        assertTrue(state.notice!!.contains("확인"))
        assertTrue(repo.createKeys.isEmpty()) // 저장은 사용자가 한다

        vm.save()
        assertEquals(
            listOf(NoteDraft("11/20 코엑스\n견적 요청", NoteSource.HANDWRITING), NoteDraft("내 메모\nF. 02-055-1235")),
            repo.createNotes.single(),
        )
    }

    @Test
    fun scanning_blocks_editing_and_saving() {
        val gate = CompletableDeferred<Unit>()
        scanner.gate = gate
        val vm = newCard()
        vm.scan("content://photo/1")
        assertTrue(vm.state.value.scanning)
        assertFalse(vm.state.value.editable)
        vm.save()
        assertTrue(repo.createKeys.isEmpty())
        gate.complete(Unit)
        assertFalse(vm.state.value.scanning)
    }

    @Test
    fun network_failure_retries_with_same_bytes() {
        val vm = newCard()
        scanner.nextError = CardError.Network(RuntimeException("끊김"))
        vm.scan("content://photo/1")
        assertTrue(vm.state.value.canRetryScan)
        assertEquals("서버에 연결하지 못했습니다", vm.state.value.scanError)
        vm.retryScan()
        assertEquals(2, scanner.sent.size)
        assertArrayEquals(scanner.sent[0], scanner.sent[1])
        assertEquals("김민수", vm.state.value.form.name)
        assertNull(vm.state.value.scanError)
    }

    @Test
    fun limit_exceeded_shows_server_message_without_retry() {
        val vm = newCard()
        scanner.nextError = CardError.Server(429, "오늘 쓸 수 있는 횟수를 다 썼습니다. 11월 29일부터 다시 쓸 수 있습니다")
        vm.scan("content://photo/1")
        assertFalse(vm.state.value.canRetryScan)
        assertTrue(vm.state.value.scanError!!.startsWith("오늘 쓸 수 있는 횟수"))
        vm.retryScan() // 다시 보낼 사진을 버렸으므로 아무 일도 하지 않는다
        assertEquals(1, scanner.sent.size)
        assertTrue(vm.state.value.editable) // 직접 입력은 계속할 수 있다
    }

    @Test
    fun unexpected_error_does_not_leave_screen_locked() {
        val vm = newCard()
        scanner.unexpected = IllegalStateException("예상 못한 오류")
        vm.scan("content://photo/1")
        assertFalse(vm.state.value.scanning)
        assertTrue(vm.state.value.editable)
        assertTrue(vm.state.value.canRetryScan)
        vm.retryScan()
        assertEquals("김민수", vm.state.value.form.name)
    }

    @Test
    fun unreadable_photo_is_not_sent() {
        reader.fail = true
        val vm = newCard()
        vm.scan("content://photo/broken")
        assertTrue(scanner.sent.isEmpty())
        assertEquals("사진을 읽지 못했습니다. 다른 사진으로 해 주세요", vm.state.value.scanError)
    }

    @Test
    fun scan_is_only_for_new_cards_with_scanner() {
        assertTrue(newCard().canScan)
        assertFalse(CardEditViewModel(null, repo, SavedStateHandle()) { "k" }.canScan)
        repo.cards["c1"] = dev.namecard.app.cards.domain.Card("c1", CardFields(name = "가"), 1)
        assertFalse(CardEditViewModel("c1", repo, SavedStateHandle(), scanner, reader) { "k" }.canScan)
    }

    @Test
    fun handwriting_note_survives_process_restart_and_errors_map_to_it() {
        val saved = SavedStateHandle()
        val vm = newCard(saved)
        vm.scan("content://photo/1")
        assertEquals("11/20 코엑스\n견적 요청", newCard(saved).state.value.handwritingNote)

        repo.nextError = CardError.Invalid(listOf(FieldProblem("notes[0]", null, "너무 깁니다")), "메모가 올바르지 않습니다")
        vm.save()
        assertEquals("너무 깁니다", vm.state.value.fieldErrors[HANDWRITING_NOTE_ERROR_KEY])
        vm.change(CardField.NAME, "김민수")
    }
}
