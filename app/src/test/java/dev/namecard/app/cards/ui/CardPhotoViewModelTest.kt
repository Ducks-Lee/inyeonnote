package dev.namecard.app.cards.ui

import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.shared.UnreadablePhoto
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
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
class CardPhotoViewModelTest {
    private val repo = FakeCardRepository()

    @Before fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())
    @After fun tearDown() = Dispatchers.resetMain()

    private suspend fun detail(): CardDetailViewModel {
        repo.create(CardFields(name = "김민수"), emptyList(), "setup")
        return CardDetailViewModel("c1", repo).also { it.refresh() }
    }

    @Test
    fun change_photo_uploads_and_updates_card_photo_id() = runTest {
        val vm = detail()
        vm.changePhoto { byteArrayOf(1, 2, 3) }
        val state = vm.state.value
        assertEquals("p1", state.card?.photoId)
        assertArrayEquals(byteArrayOf(1, 2, 3), repo.photos["c1"])
        assertEquals("사진을 붙였습니다", state.photoMessage)
        assertFalse(state.photoBusy)
    }

    @Test
    fun second_photo_says_changed() = runTest {
        val vm = detail()
        vm.changePhoto { byteArrayOf(1) }
        vm.changePhoto { byteArrayOf(2) }
        assertEquals("사진을 바꿨습니다", vm.state.value.photoMessage)
    }

    @Test
    fun remove_photo_clears_photo_id() = runTest {
        val vm = detail()
        vm.changePhoto { byteArrayOf(1) }
        vm.removePhoto()
        assertNull(vm.state.value.card?.photoId)
        assertNull(repo.photos["c1"])
        assertEquals("사진을 지웠습니다", vm.state.value.photoMessage)
    }

    @Test
    fun server_rejection_shows_message_and_keeps_old_photo() = runTest {
        val vm = detail()
        vm.changePhoto { byteArrayOf(1) }
        repo.nextError = CardError.Invalid(emptyList(), "JPEG, PNG, WebP 사진만 올릴 수 있습니다")
        vm.changePhoto { byteArrayOf(9) }
        assertEquals("JPEG, PNG, WebP 사진만 올릴 수 있습니다", vm.state.value.photoError)
        assertEquals("p1", vm.state.value.card?.photoId)
    }

    @Test
    fun unreadable_picked_image_shows_message_without_upload() = runTest {
        val vm = detail()
        vm.changePhoto { throw UnreadablePhoto("사진을 읽을 수 없습니다") }
        assertEquals("사진을 읽을 수 없습니다", vm.state.value.photoError)
        assertNull(vm.state.value.card?.photoId)
        assertFalse(vm.state.value.photoBusy)
    }

    @Test
    fun refresh_drops_photo_removed_on_server() = runTest {
        // 상대가 사진을 비공개로 돌려 서버가 복사본을 지운 상황. 화면에 돌아오면 다시 받아 사진을 내린다
        val vm = detail()
        vm.changePhoto { byteArrayOf(1) }
        repo.deletePhoto("c1")
        vm.refresh()
        assertNull(vm.state.value.card?.photoId)
    }

    @Test
    fun refresh_is_skipped_while_photo_upload_runs() = runTest {
        val vm = detail()
        val gate = CompletableDeferred<Unit>()
        vm.changePhoto { gate.await(); byteArrayOf(1) }
        assertTrue(vm.state.value.photoBusy)
        vm.refresh() // 올리는 중에는 다시 받지 않는다(예전 사진 번호로 덮어쓰지 않게)
        assertFalse(vm.state.value.loading)
        gate.complete(Unit)
        assertEquals("p1", vm.state.value.card?.photoId)
    }

    @Test
    fun overlapping_refresh_calls_fetch_once() = runTest {
        val vm = detail()
        val gate = CompletableDeferred<Unit>()
        var gets = 0
        repo.beforeGet = { gets++; gate.await() }
        vm.refresh()
        vm.refresh() // 첫 번째가 끝나지 않았으므로 건너뛴다
        gate.complete(Unit)
        assertEquals(1, gets)
        assertFalse(vm.state.value.loading)
    }

    @Test
    fun remove_without_photo_does_nothing() = runTest {
        val vm = detail()
        vm.removePhoto()
        assertNull(vm.state.value.photoMessage)
    }
}
