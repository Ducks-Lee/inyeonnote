package dev.namecard.app.notices.ui

import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardChanges
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.MergeCandidate
import dev.namecard.app.cards.domain.MergeRecord
import dev.namecard.app.cards.domain.MergeRequest
import dev.namecard.app.cards.domain.MergeResult
import dev.namecard.app.cards.domain.Note
import dev.namecard.app.cards.domain.NoteDraft
import dev.namecard.app.cards.domain.UndoResult
import dev.namecard.app.notices.domain.NoticeChannel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Test

/** 목록만 돌려주는 가짜 저장소. 공지 화면은 목록 말고는 쓰지 않는다. */
private class ListOnlyCards(var cards: List<Card>) : CardRepository {
    override suspend fun list(): List<Card> = cards
    override suspend fun get(id: String): Card = throw CardError.NotFound("없음")
    override suspend fun create(fields: CardFields, notes: List<NoteDraft>, requestKey: String): Card = error("쓰지 않음")
    override suspend fun update(id: String, changes: CardChanges, expectedVersion: Int): Card = error("쓰지 않음")
    override suspend fun delete(id: String): Unit = error("쓰지 않음")
    override suspend fun addNote(cardId: String, draft: NoteDraft, requestKey: String): Note = error("쓰지 않음")
    override suspend fun updateNote(cardId: String, noteId: String, text: String, expectedVersion: Int): Note = error("쓰지 않음")
    override suspend fun deleteNote(cardId: String, noteId: String): Unit = error("쓰지 않음")
    override suspend fun mergeCandidates(cardId: String): List<MergeCandidate> = error("쓰지 않음")
    override suspend fun merge(request: MergeRequest, requestKey: String): MergeResult = error("쓰지 않음")
    override suspend fun undoMerge(mergeId: String, requestKey: String): UndoResult = error("쓰지 않음")
    override suspend fun undoableMerges(cardId: String): List<MergeRecord> = error("쓰지 않음")
}

@OptIn(ExperimentalCoroutinesApi::class)
class NoticeViewModelTest {
    private val repo = ListOnlyCards(
        listOf(
            Card("a", CardFields(name = "김민수", company = "A회사", phones = listOf("010-0111-1111")), 1),
            Card("b", CardFields(name = "이영희", phones = listOf("02-023-4567")), 1),
            Card("c", CardFields(name = "박준호", phones = listOf("010-0333-3333")), 1),
        ),
    )

    @Before fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())
    @After fun tearDown() = Dispatchers.resetMain()

    @Test
    fun pick_write_and_send_in_picked_order() {
        val vm = NoticeViewModel(repo)
        vm.toWrite()
        assertEquals("받을 사람을 한 명 이상 골라 주세요", vm.state.value.problem)

        vm.changeQuery("박준")
        assertEquals(listOf("c"), vm.state.value.visibleCards.map { it.id })
        vm.toggle("c")
        vm.changeQuery("")
        vm.toggle("a")
        vm.toWrite()
        assertEquals(NoticeStep.WRITE, vm.state.value.step)

        vm.start()
        assertEquals("보낼 글을 써 주세요", vm.state.value.problem)
        vm.changeText(" 연말 모임 안내 ")
        vm.start()
        val session = vm.state.value.session!!
        assertEquals(NoticeStep.SEND, vm.state.value.step)
        assertEquals("연말 모임 안내", session.text)
        assertEquals(listOf("c", "a"), session.recipients.map { it.cardId })
        assertEquals("c", session.nextSms?.cardId)
    }

    @Test
    fun going_back_from_send_drops_progress_but_keeps_text() {
        val vm = NoticeViewModel(repo)
        vm.toggle("a")
        vm.toWrite()
        vm.changeText("글")
        vm.chooseChannel(NoticeChannel.KAKAO)
        vm.start()
        assertEquals(false, vm.state.value.hasProgress)
        vm.kakaoOpened()
        vm.toggleSent("a")
        assertEquals(true, vm.state.value.hasProgress)

        vm.back()
        assertEquals(NoticeStep.WRITE, vm.state.value.step)
        assertNull(vm.state.value.session)
        assertEquals("글", vm.state.value.text)
    }

    @Test
    fun returning_from_sms_app_asks_whether_it_was_sent() {
        val vm = NoticeViewModel(repo)
        vm.toggle("a")
        vm.toWrite()
        vm.changeText("글")
        vm.start()
        vm.smsOpened("a")
        assertNull(vm.state.value.session?.askingRecipient)
        vm.returned()
        assertEquals("a", vm.state.value.session?.askingRecipient?.cardId)
        vm.answer(true)
        assertEquals(setOf("a"), vm.state.value.session?.sent)
    }

    @Test
    fun sms_open_failure_shows_message_and_allows_retry() {
        val vm = NoticeViewModel(repo)
        vm.toggle("a")
        vm.toWrite()
        vm.changeText("글")
        vm.start()
        vm.smsOpened("a")
        vm.smsOpenFailed("a")
        assertEquals("a", vm.state.value.session?.nextSms?.cardId)
        assertEquals("문자 앱을 열지 못했습니다. 문자 앱이 있는지 확인해 주세요.", vm.state.value.message)
        vm.messageShown()
        assertNull(vm.state.value.message)
    }

    @Test
    fun cards_deleted_meanwhile_drop_out_of_selection_on_refresh() {
        val vm = NoticeViewModel(repo)
        vm.toggle("a")
        vm.toggle("b")
        repo.cards = repo.cards.filter { it.id != "b" }
        vm.refresh()
        assertEquals(listOf("a"), vm.state.value.selected)
    }
}
