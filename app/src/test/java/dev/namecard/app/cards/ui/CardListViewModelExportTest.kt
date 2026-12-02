package dev.namecard.app.cards.ui

import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.ExportFormat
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

@OptIn(ExperimentalCoroutinesApi::class)
class CardListViewModelExportTest {
    private val dispatcher = UnconfinedTestDispatcher()
    private val repo = FakeCardRepository()

    @Before fun setUp() = Dispatchers.setMain(dispatcher)
    @After fun tearDown() = Dispatchers.resetMain()

    private fun vm() = CardListViewModel(repo, dispatcher, dispatcher)

    @Test
    fun export_uses_fresh_list_from_server() = runTest {
        repo.create(CardFields(name = "김민수"), emptyList(), "k1")
        val vm = vm()
        vm.prepareExport(ExportFormat.CSV, includeNotes = false, action = ExportAction.SAVE)
        val export = vm.state.value.export
        assertEquals(1, export.ready!!.count)
        assertFalse(export.offline)
        vm.exportHandled("명함 1장을 내보냈습니다.")
        assertEquals("명함 1장을 내보냈습니다.", vm.state.value.export.message)
    }

    @Test
    fun network_failure_falls_back_to_list_on_screen_and_says_so() = runTest {
        repo.create(CardFields(name = "김민수"), emptyList(), "k1")
        repo.create(CardFields(name = "이영희"), emptyList(), "k2")
        val vm = vm()
        vm.refresh() // 화면이 목록 두 장을 들고 있다
        repo.nextError = CardError.Network(RuntimeException("끊김"))
        vm.prepareExport(ExportFormat.VCF, includeNotes = false, action = ExportAction.SHARE)
        val export = vm.state.value.export
        assertEquals(2, export.ready!!.count)
        assertTrue(export.offline)
        vm.exportLaunched()
        vm.exportHandled("명함 2장을 보낼 앱을 고르세요.")
        assertEquals("명함 2장을 보낼 앱을 고르세요. $OFFLINE_EXPORT_NOTE", vm.state.value.export.message)
    }

    @Test
    fun leaving_before_launch_drops_the_ready_file() = runTest {
        repo.create(CardFields(name = "김민수"), emptyList(), "k1")
        val vm = vm()
        vm.prepareExport(ExportFormat.CSV, includeNotes = false, action = ExportAction.SAVE)
        assertNotNull(vm.state.value.export.ready)
        vm.abandonExport()
        assertNull(vm.state.value.export.ready)
        assertFalse(vm.state.value.export.preparing)
        // 버린 뒤에는 새로 내보낼 수 있다
        vm.prepareExport(ExportFormat.CSV, includeNotes = false, action = ExportAction.SAVE)
        assertNotNull(vm.state.value.export.ready)
    }

    @Test
    fun leaving_after_launch_keeps_waiting_for_the_result() = runTest {
        repo.create(CardFields(name = "김민수"), emptyList(), "k1")
        val vm = vm()
        vm.prepareExport(ExportFormat.CSV, includeNotes = false, action = ExportAction.SAVE)
        vm.exportLaunched()
        vm.abandonExport()
        assertNotNull(vm.state.value.export.ready)
        vm.exportHandled("명함 1장을 내보냈습니다.")
        assertEquals("명함 1장을 내보냈습니다.", vm.state.value.export.message)
    }

    @Test
    fun network_failure_with_nothing_loaded_explains() = runTest {
        val vm = vm()
        repo.nextError = CardError.Network(RuntimeException("끊김"))
        vm.prepareExport(ExportFormat.CSV, includeNotes = false, action = ExportAction.SAVE)
        val export = vm.state.value.export
        assertNull(export.ready)
        assertTrue(export.message!!.startsWith("불러온 명함이 없어 내보낼 수 없습니다"))
    }

    @Test
    fun server_error_is_reported_not_replaced_by_old_list() = runTest {
        repo.create(CardFields(name = "김민수"), emptyList(), "k1")
        val vm = vm()
        vm.refresh()
        for (error in listOf(CardError.Server(401, "로그인이 필요합니다"), CardError.Server(503, "서버 점검 중"))) {
            repo.nextError = error
            vm.prepareExport(ExportFormat.CSV, includeNotes = false, action = ExportAction.SAVE)
            val export = vm.state.value.export
            assertNull(export.ready)
            assertNotNull(export.message)
            assertTrue(export.message!!.contains(error.message!!))
            vm.exportMessageShown()
        }
    }

    @Test
    fun cancel_save_has_no_message() = runTest {
        repo.create(CardFields(name = "김민수"), emptyList(), "k1")
        val vm = vm()
        vm.prepareExport(ExportFormat.CSV, includeNotes = false, action = ExportAction.SAVE)
        vm.exportLaunched()
        vm.exportHandled(null)
        assertNull(vm.state.value.export.message)
        assertNull(vm.state.value.export.ready)
    }
}
