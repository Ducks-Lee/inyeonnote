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
import dev.namecard.app.notices.domain.NoticeGroup
import dev.namecard.app.notices.domain.NoticeRelations
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

// 공지 받을 사람을 관계 분류로 고르기와, 보낸 사람을 공지 기록으로 남기기.
// 카카오톡으로 보내는 흐름만 써서 전화번호 없이 시험한다.

private class Cards(private val cards: List<Card>) : CardRepository {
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

private class FakeRelations(var fail: Boolean = false) : NoticeRelations {
    val logged = mutableListOf<Map<String, String>>()
    override suspend fun groups() = listOf(
        NoticeGroup("g1", "동창 > 대학", setOf("a", "c", "deleted")),
        NoticeGroup("g2", "거래처", setOf("b")),
    )

    override suspend fun logSent(entryIds: Map<String, String>) {
        logged += entryIds
        if (fail) throw IllegalStateException("서버 오류")
    }
}

@OptIn(ExperimentalCoroutinesApi::class)
class NoticeGroupPickTest {
    private val cards = Cards(
        listOf(
            Card("a", CardFields(name = "김민수"), 1),
            Card("b", CardFields(name = "이영희"), 1),
            Card("c", CardFields(name = "박준호"), 1),
        ),
    )
    private var ids = 0

    @Before
    fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())

    @After
    fun tearDown() = Dispatchers.resetMain()

    private fun sendToAllSelected(vm: NoticeViewModel) {
        vm.toWrite()
        vm.changeText("송년회 안내")
        vm.chooseChannel(NoticeChannel.KAKAO)
        vm.start()
    }

    @Test
    fun picking_a_group_adds_its_cards_once() {
        val vm = NoticeViewModel(cards, FakeRelations()) { "id-${ids++}" }
        assertEquals(2, vm.state.value.groups.size)
        vm.toggle("c")
        vm.addGroup("g1")
        // 이미 고른 사람은 그대로, 지워진 명함은 빼고 더한다
        assertEquals(listOf("c", "a"), vm.state.value.selected)
        assertTrue(vm.state.value.message!!.contains("1명"))
        vm.toggle("a") // 한 명씩 뺄 수 있다
        assertEquals(listOf("c"), vm.state.value.selected)
    }

    @Test
    fun finishing_logs_only_people_marked_sent() {
        val relations = FakeRelations()
        val vm = NoticeViewModel(cards, relations) { "id-${ids++}" }
        vm.addGroup("g1")
        vm.addGroup("g2")
        sendToAllSelected(vm)
        vm.toggleSent("a")
        vm.toggleSent("b")
        vm.finish()
        assertEquals(listOf(mapOf("a" to "id-0", "b" to "id-1")), relations.logged)
        assertTrue(vm.state.value.finished)
    }

    @Test
    fun failed_log_keeps_screen_and_retries_with_same_ids_then_closes() {
        val relations = FakeRelations(fail = true)
        val vm = NoticeViewModel(cards, relations) { "id-${ids++}" }
        vm.addGroup("g2")
        sendToAllSelected(vm)
        vm.toggleSent("b")
        vm.finish()
        assertFalse(vm.state.value.finished)
        assertTrue(vm.state.value.logFailed)
        // 한 번 더 누르면 기록 없이 닫는다
        vm.finish()
        assertTrue(vm.state.value.finished)
        assertEquals(1, relations.logged.size)
    }

    @Test
    fun finishing_without_sent_people_closes_without_logging() {
        val relations = FakeRelations()
        val vm = NoticeViewModel(cards, relations)
        vm.finish()
        assertTrue(vm.state.value.finished)
        assertTrue(relations.logged.isEmpty())
    }
}
