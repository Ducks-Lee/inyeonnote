package dev.namecard.app.cards.ui

import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardField
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.MergeCandidate
import dev.namecard.app.cards.domain.MergeRecord
import dev.namecard.app.cards.domain.MergeResult
import dev.namecard.app.cards.domain.MergeSide
import dev.namecard.app.cards.domain.UndoResult
import androidx.lifecycle.SavedStateHandle
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.IOException
import java.time.Instant

@OptIn(ExperimentalCoroutinesApi::class)
class CardMergeViewModelTest {
    private val repo = FakeCardRepository()
    private var keyCount = 0
    private val t0 = Instant.parse("2026-11-01T00:00:00Z")
    private val t1 = Instant.parse("2026-11-28T00:00:00Z")

    @Before fun setUp() {
        Dispatchers.setMain(UnconfinedTestDispatcher())
        repo.cards["a"] = Card("a", CardFields(name = "김민수", company = "가나"), 1, createdAt = t0)
        repo.cards["b"] = Card("b", CardFields(name = "김민수", company = "가나전자"), 2, createdAt = t1)
        repo.mergeResult = { r -> MergeResult(repo.cards.getValue(r.firstId).copy(version = 2), "m1", t1.plusSeconds(30L * 86400)) }
    }

    @After fun tearDown() = Dispatchers.resetMain()

    private fun vm() = CardMergeViewModel("a", "b", repo) { "merge-key-${++keyCount}" }

    @Test
    fun loads_both_cards_and_merges_with_chosen_fields() {
        val vm = vm()
        assertNotNull(vm.state.value.draft)
        assertNull(vm.state.value.warning)
        vm.choose(CardField.COMPANY, MergeSide.FIRST)
        vm.merge()
        assertEquals("a", vm.state.value.mergedCardId)
        val sent = repo.mergeRequests.single()
        assertEquals(mapOf(CardField.COMPANY to MergeSide.FIRST), sent.choices)
        assertEquals(1, sent.firstVersion)
        assertEquals(2, sent.secondVersion)
    }

    @Test
    fun after_network_failure_choices_are_locked_and_retry_resends_same_request_and_key() {
        val vm = vm()
        vm.choose(CardField.COMPANY, MergeSide.FIRST)
        repo.nextError = CardError.Network(IOException("끊김"))
        vm.merge()
        assertTrue(vm.state.value.awaitingResult)
        vm.choose(CardField.COMPANY, MergeSide.SECOND) // 결과를 모르는 동안에는 바뀌지 않는다
        assertEquals(MergeSide.FIRST, vm.state.value.draft!!.sideFor(CardField.COMPANY))
        vm.merge()
        assertEquals(repo.mergeKeys[0], repo.mergeKeys[1])
        assertEquals(repo.mergeRequests[0], repo.mergeRequests[1])
        assertEquals("a", vm.state.value.mergedCardId)
    }

    @Test
    fun after_rejection_next_merge_uses_new_key() {
        val vm = vm()
        repo.nextError = CardError.Invalid(emptyList(), "메모가 너무 많습니다")
        vm.merge()
        assertFalse(vm.state.value.awaitingResult)
        vm.choose(CardField.COMPANY, MergeSide.FIRST)
        vm.merge()
        assertTrue(repo.mergeKeys[0] != repo.mergeKeys[1])
    }

    @Test
    fun recreated_screen_resends_pending_request_before_loading_cards() {
        val saved = SavedStateHandle()
        val vm = CardMergeViewModel("a", "b", repo, saved) { "merge-key-${++keyCount}" }
        vm.choose(CardField.COMPANY, MergeSide.FIRST)
        repo.nextError = CardError.Network(IOException("응답 전에 앱이 정리됨"))
        vm.merge()
        // 서버는 처리했고 지운 명함은 없어졌다. 다시 뜬 화면은 명함을 불러오기 전에 같은 요청을 다시 보낸다
        repo.cards.remove("b")
        val restored = CardMergeViewModel("a", "b", repo, saved) { "merge-key-${++keyCount}" }
        assertEquals("a", restored.state.value.mergedCardId)
        assertNull(restored.state.value.goneMessage)
        assertEquals(repo.mergeKeys[0], repo.mergeKeys[1])
        assertEquals(repo.mergeRequests[0], repo.mergeRequests[1])
    }

    @Test
    fun recreated_screen_shows_comparison_with_previous_choices_when_server_rejects() {
        val saved = SavedStateHandle()
        val vm = CardMergeViewModel("a", "b", repo, saved) { "merge-key-${++keyCount}" }
        vm.choose(CardField.COMPANY, MergeSide.FIRST)
        repo.nextError = CardError.Network(IOException("끊김"))
        vm.merge()
        repo.nextError = CardError.ChangedElsewhere("먼저 고침")
        val restored = CardMergeViewModel("a", "b", repo, saved) { "merge-key-${++keyCount}" }
        val s = restored.state.value
        assertFalse(s.awaitingResult)
        assertNotNull(s.draft)
        assertEquals(MergeSide.FIRST, s.draft!!.sideFor(CardField.COMPANY))
        assertNotNull(s.message)
    }

    @Test
    fun merge_is_blocked_until_undo_history_check_finishes() = runTest {
        val gate = CompletableDeferred<Unit>()
        repo.beforeUndoableMerges = { gate.await() }
        val vm = vm()
        assertNotNull(vm.state.value.draft)
        assertFalse(vm.state.value.warningChecked)
        assertFalse(vm.state.value.canSubmit)
        vm.merge()
        assertTrue(repo.mergeRequests.isEmpty())
        gate.complete(Unit)
        assertTrue(vm.state.value.warningChecked)
        vm.merge()
        assertEquals(1, repo.mergeRequests.size)
    }

    @Test
    fun failed_history_check_counts_as_checked_with_warning() {
        repo.undoableMergesError = CardError.Network(IOException("끊김"))
        val vm = vm()
        assertTrue(vm.state.value.warningChecked)
        assertNotNull(vm.state.value.warning)
        assertTrue(vm.state.value.canSubmit)
    }

    @Test
    fun changed_elsewhere_blocks_merge_until_reloaded_with_latest_versions() {
        val vm = vm()
        vm.choose(CardField.COMPANY, MergeSide.FIRST)
        repo.nextError = CardError.ChangedElsewhere("먼저 고침")
        vm.merge()
        assertTrue(vm.state.value.changedElsewhere)
        vm.merge() // 다시 비교하기 전에는 보내지 않는다
        assertEquals(1, repo.mergeRequests.size)
        repo.cards["b"] = repo.cards.getValue("b").copy(version = 3)
        vm.load()
        assertFalse(vm.state.value.changedElsewhere)
        assertEquals(MergeSide.FIRST, vm.state.value.draft!!.sideFor(CardField.COMPANY)) // 고른 칸은 그대로
        vm.merge()
        assertEquals(3, repo.mergeRequests.last().secondVersion)
    }

    @Test
    fun not_found_shows_gone_message() {
        repo.cards.remove("b")
        val vm = vm()
        assertNotNull(vm.state.value.goneMessage)
    }

    @Test
    fun merge_not_found_and_gone_result_show_gone_message() {
        val vm = vm()
        repo.nextError = CardError.NotFound("없음")
        vm.merge()
        assertNotNull(vm.state.value.goneMessage)
        val vm2 = vm()
        repo.nextError = CardError.Server(410, "이미 지움")
        vm2.merge()
        assertNotNull(vm2.state.value.goneMessage)
    }

    @Test
    fun warns_when_card_to_delete_has_undoable_merge() {
        repo.records["b"] = listOf(MergeRecord("m0", "이영희", t0, t1))
        assertTrue(vm().state.value.warning!!.contains("이영희"))
        repo.records.remove("b")
        repo.records["a"] = listOf(MergeRecord("m0", "이영희", t0, t1)) // 남길 명함의 기록은 남으므로 경고하지 않는다
        assertNull(vm().state.value.warning)
    }
}

@OptIn(ExperimentalCoroutinesApi::class)
class CardDetailMergeTest {
    private val repo = FakeCardRepository()
    private val t0 = Instant.parse("2026-11-01T00:00:00Z")
    private val t1 = Instant.parse("2026-11-28T00:00:00Z")
    private val other = Card("x", CardFields(name = "김민수"), 1)

    @Before fun setUp() {
        Dispatchers.setMain(UnconfinedTestDispatcher())
        repo.cards["c1"] = Card("c1", CardFields(name = "김민수"), 1)
    }

    @After fun tearDown() = Dispatchers.resetMain()

    @Test
    fun asks_after_new_card_only_when_candidates_exist() {
        repo.candidates["c1"] = listOf(MergeCandidate(other, strong = true, reasons = listOf("휴대폰 번호가 같아요")))
        val vm = CardDetailViewModel("c1", repo, askMerge = true)
        assertEquals(1, vm.state.value.candidates!!.size)
        vm.dismissCandidates()
        assertNull(vm.state.value.candidates)

        repo.candidates.clear()
        val quiet = CardDetailViewModel("c1", repo, askMerge = true)
        assertNull(quiet.state.value.candidates)
        assertNull(quiet.state.value.mergeMessage) // 후보가 없으면 조용히 넘어간다
    }

    @Test
    fun candidate_lookup_failure_after_save_is_quiet_but_manual_lookup_reports() {
        repo.nextError = CardError.Network(IOException("끊김"))
        val vm = CardDetailViewModel("c1", repo, askMerge = true)
        assertNull(vm.state.value.mergeMessage)
        vm.findCandidates()
        assertEquals("같은 사람으로 보이는 명함이 없습니다.", vm.state.value.mergeMessage)
    }

    @Test
    fun undo_restores_and_reports_when_fields_were_kept() {
        repo.records["c1"] = listOf(MergeRecord("m1", "이영희", t0, t1))
        repo.undoResult = { UndoResult(repo.cards.getValue("c1").copy(version = 3), other, targetFieldsRestored = false) }
        val vm = CardDetailViewModel("c1", repo).also { it.refresh() }
        val record = vm.state.value.mergeRecords.single()
        repo.records.remove("c1")
        vm.undoMerge(record)
        assertTrue(vm.state.value.mergeMessage!!.contains("칸 값은 그대로"))
        assertTrue(vm.state.value.mergeRecords.isEmpty())
        assertEquals(3, vm.state.value.card!!.version)
    }

    @Test
    fun undo_message_survives_history_reload_failure() {
        repo.records["c1"] = listOf(MergeRecord("m1", "이영희", t0, t1))
        repo.undoResult = { UndoResult(repo.cards.getValue("c1"), other, targetFieldsRestored = true) }
        val vm = CardDetailViewModel("c1", repo).also { it.refresh() }
        repo.undoableMergesError = CardError.Network(IOException("끊김"))
        vm.undoMerge(vm.state.value.mergeRecords.single())
        assertTrue(vm.state.value.mergeMessage!!.contains("되돌렸습니다"))
        assertNotNull(vm.state.value.mergeRecordsError)
    }

    @Test
    fun undo_unavailable_shows_reason_and_retry_uses_same_key() {
        repo.records["c1"] = listOf(MergeRecord("m1", "이영희", t0, t1))
        val vm = CardDetailViewModel("c1", repo).also { it.refresh() }
        val record = vm.state.value.mergeRecords.single()
        repo.nextError = CardError.Network(IOException("끊김"))
        vm.undoMerge(record)
        repo.nextError = CardError.MergeUndoUnavailable("되돌릴 수 있는 기간(30일)이 지났습니다")
        vm.undoMerge(record)
        assertEquals("되돌릴 수 있는 기간(30일)이 지났습니다", vm.state.value.mergeMessage)
        assertEquals(repo.undoKeys[0], repo.undoKeys[1])
    }
}
