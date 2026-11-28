package dev.namecard.app.recordings.ui

import dev.namecard.app.recordings.domain.ActiveRecording
import dev.namecard.app.recordings.domain.AudioRecorder
import dev.namecard.app.recordings.domain.Recording
import dev.namecard.app.recordings.domain.RecordingError
import dev.namecard.app.recordings.domain.RecordingRepository
import dev.namecard.app.recordings.domain.RecordingStatus
import dev.namecard.app.recordings.domain.RecordingUploads
import dev.namecard.app.recordings.domain.UploadState
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.File

private fun rec(status: RecordingStatus, summary: String = "", canRetry: Boolean = false) =
    Recording("m1", status, 95, if (status == RecordingStatus.TRANSCRIBING) "" else "전체 글", summary, "", canRetry)

private class FakeRepo : RecordingRepository {
    val answers = ArrayDeque<Any>() // Recording 또는 RecordingError
    var gets = 0
    var deleted = false
    override suspend fun upload(meetingId: String, audio: File, durationSeconds: Int, uploadKey: String) =
        error("화면은 올리지 않는다")
    override suspend fun get(meetingId: String): Recording {
        gets++
        return when (val a = answers.removeFirstOrNull() ?: throw RecordingError.NotFound("없음")) {
            is RecordingError -> throw a
            else -> a as Recording
        }
    }
    override suspend fun retrySummary(meetingId: String) = rec(RecordingStatus.SUMMARIZING)
    override suspend fun delete(meetingId: String) { deleted = true }
}

private class FakeRecorder : AudioRecorder {
    override val active = MutableStateFlow<ActiveRecording?>(null)
    var starts = 0
    override fun start(meetingId: String) { starts++; active.value = ActiveRecording(meetingId, 1000) }
    override fun stop() { active.value = null }
}

private class FakeUploads : RecordingUploads {
    val flow = MutableStateFlow<UploadState>(UploadState.Idle)
    var retried = false
    var discarded = false
    override fun state(meetingId: String): Flow<UploadState> = flow
    override fun retry(meetingId: String) { retried = true }
    override fun discard(meetingId: String) { discarded = true }
}

@OptIn(ExperimentalCoroutinesApi::class)
class RecordingViewModelTest {
    private val dispatcher = StandardTestDispatcher()
    private val repo = FakeRepo()
    private val recorder = FakeRecorder()
    private val uploads = FakeUploads()

    @Before fun setUp() = Dispatchers.setMain(dispatcher)
    @After fun tearDown() = Dispatchers.resetMain()

    private fun TestScope.vm(): RecordingViewModel = RecordingViewModel("m1", repo, recorder, uploads).also { runCurrent() }

    @Test
    fun no_recording_yet_can_start() = runTest(dispatcher) {
        val vm = vm()
        assertNull(vm.state.value.recording)
        assertTrue(vm.state.value.canStart)
        vm.start()
        runCurrent()
        assertTrue(vm.state.value.recordingHere)
        assertFalse(vm.state.value.canStart)
        vm.start() // 녹음 중에는 두 번 시작하지 않는다
        assertEquals(1, recorder.starts)
    }

    @Test
    fun other_meeting_recording_blocks_start() = runTest(dispatcher) {
        recorder.active.value = ActiveRecording("m2", 0)
        val vm = vm()
        assertTrue(vm.state.value.recordingElsewhere)
        assertFalse(vm.state.value.canStart)
    }

    @Test
    fun polls_until_done_after_upload() = runTest(dispatcher) {
        val vm = vm() // 처음엔 기록 없음
        repo.answers.addAll(listOf(rec(RecordingStatus.TRANSCRIBING), rec(RecordingStatus.SUMMARIZING), rec(RecordingStatus.DONE, "## 요약")))
        uploads.flow.value = UploadState.Uploading
        runCurrent()
        assertFalse(vm.state.value.canStart)
        uploads.flow.value = UploadState.Done
        runCurrent()
        assertEquals(RecordingStatus.TRANSCRIBING, vm.state.value.recording?.status)
        advanceTimeBy(POLL_MILLIS + 1)
        assertEquals(RecordingStatus.SUMMARIZING, vm.state.value.recording?.status)
        advanceTimeBy(POLL_MILLIS + 1)
        assertEquals("## 요약", vm.state.value.recording?.summary)
        val calls = repo.gets
        advanceTimeBy(POLL_MILLIS * 3)
        assertEquals(calls, repo.gets) // 끝나면 더 묻지 않는다
        assertTrue(vm.state.value.canStart)
    }

    @Test
    fun keeps_polling_after_network_error_while_processing() = runTest(dispatcher) {
        repo.answers.addAll(
            listOf(rec(RecordingStatus.TRANSCRIBING), RecordingError.Network(RuntimeException()), rec(RecordingStatus.DONE, "## 요약")),
        )
        val vm = vm()
        assertEquals(RecordingStatus.TRANSCRIBING, vm.state.value.recording?.status)
        advanceTimeBy(POLL_MILLIS + 1) // 네트워크 오류: 멈추지 않고 알린 뒤 다시 묻는다
        assertEquals("서버에 연결하지 못했습니다", vm.state.value.message)
        advanceTimeBy(POLL_MILLIS + 1)
        assertEquals(RecordingStatus.DONE, vm.state.value.recording?.status)
        assertNull(vm.state.value.message)
    }

    @Test
    fun insert_summary_appends_and_tells_to_save() = runTest(dispatcher) {
        repo.answers += rec(RecordingStatus.DONE, "## 할 일")
        val vm = vm()
        var summary = "내 메모"
        vm.insertInto(summary) { summary = it }
        assertEquals("내 메모\n\n## 할 일", summary)
        assertTrue(vm.state.value.message!!.contains("[저장]"))
        vm.insertInto(summary) { summary = it + "바뀌면 안 됨" }
        assertEquals("내 메모\n\n## 할 일", summary)
    }

    @Test
    fun retry_summary_and_delete() = runTest(dispatcher) {
        repo.answers += rec(RecordingStatus.FAILED, canRetry = true)
        val vm = vm()
        assertTrue(vm.state.value.recording!!.canRetrySummary)
        repo.answers += rec(RecordingStatus.DONE, "## 요약")
        vm.retrySummary()
        runCurrent()
        advanceTimeBy(POLL_MILLIS + 1)
        assertEquals(RecordingStatus.DONE, vm.state.value.recording?.status)
        vm.deleteRecording()
        runCurrent()
        assertTrue(repo.deleted)
        assertNull(vm.state.value.recording)
    }

    @Test
    fun unavailable_server_hides_quietly_and_other_errors_show() = runTest(dispatcher) {
        repo.answers += RecordingError.Unavailable("꺼짐")
        assertNull(vm().state.value.message)
        repo.answers += RecordingError.Network(RuntimeException())
        assertEquals("서버에 연결하지 못했습니다", vm().state.value.message)
    }

    @Test
    fun failed_upload_can_be_retried_or_discarded() = runTest(dispatcher) {
        val vm = vm()
        uploads.flow.value = UploadState.Failed("한도 초과", canRetry = true)
        runCurrent()
        vm.retryUpload()
        vm.discardUpload()
        assertTrue(uploads.retried && uploads.discarded)
    }
}
