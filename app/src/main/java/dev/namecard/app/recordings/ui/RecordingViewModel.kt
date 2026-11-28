package dev.namecard.app.recordings.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.recordings.domain.AudioRecorder
import dev.namecard.app.recordings.domain.Recording
import dev.namecard.app.recordings.domain.RecordingError
import dev.namecard.app.recordings.domain.RecordingRepository
import dev.namecard.app.recordings.domain.RecordingUploads
import dev.namecard.app.recordings.domain.SummaryInsert
import dev.namecard.app.recordings.domain.UploadState
import dev.namecard.app.recordings.domain.insertSummary
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

// 표현 계층(상태): 회의 화면의 녹음 칸. 녹음 시작·멈춤, 올리기 상태, 서버 처리 상태를 몇 초마다 물어 보여 준다.

/** 서버 처리 상태를 다시 묻는 간격. */
const val POLL_MILLIS = 3_000L

/** 처리 중에 상태를 묻다 잠깐 오류가 나면(네트워크, 서버 일시 오류) 간격을 늘려 다시 묻는다. 가장 긴 간격. */
const val MAX_RETRY_MILLIS = 60_000L

data class RecordingUiState(
    val recordingHere: Boolean = false, // 이 회의를 녹음 중
    val recordingElsewhere: Boolean = false, // 다른 회의를 녹음 중(이 회의는 시작할 수 없다)
    val startedAtMillis: Long? = null,
    val upload: UploadState = UploadState.Idle,
    val recording: Recording? = null,
    val loading: Boolean = false,
    val busy: Boolean = false, // 요약 다시 하기, 지우기 요청 중
    val message: String? = null,
) {
    /** 지금 새 녹음을 시작할 수 있는지. 녹음 중, 올리는 중, 서버가 처리 중이면 안 된다. */
    val canStart: Boolean
        get() = !recordingHere && !recordingElsewhere && upload !is UploadState.Uploading &&
            recording?.status?.inProgress != true && !busy
}

class RecordingViewModel(
    private val meetingId: String,
    private val repository: RecordingRepository,
    private val recorder: AudioRecorder,
    private val uploads: RecordingUploads,
) : ViewModel() {
    private val _state = MutableStateFlow(RecordingUiState())
    val state: StateFlow<RecordingUiState> = _state.asStateFlow()
    private var polling: Job? = null

    init {
        viewModelScope.launch {
            recorder.active.collect { active ->
                _state.update {
                    it.copy(
                        recordingHere = active?.meetingId == meetingId,
                        recordingElsewhere = active != null && active.meetingId != meetingId,
                        startedAtMillis = active?.takeIf { a -> a.meetingId == meetingId }?.startedAtMillis,
                    )
                }
            }
        }
        viewModelScope.launch {
            var previous: UploadState = UploadState.Idle
            uploads.state(meetingId).collect { upload ->
                _state.update { it.copy(upload = upload) }
                // 올리기가 끝나면 서버 처리 상태를 보기 시작한다
                if (upload is UploadState.Done && previous !is UploadState.Done) refresh()
                previous = upload
            }
        }
        refresh()
    }

    fun start() {
        if (!_state.value.canStart) return
        _state.update { it.copy(message = null) }
        recorder.start(meetingId)
    }

    fun stop() = recorder.stop()

    fun retryUpload() = uploads.retry(meetingId)

    fun discardUpload() = uploads.discard(meetingId)

    /** 서버에서 녹음 처리 상태를 읽는다. 처리 중이면 끝날 때까지 몇 초마다 다시 읽는다. */
    fun refresh() {
        polling?.cancel()
        polling = viewModelScope.launch {
            _state.update { it.copy(loading = it.recording == null) }
            var wait = POLL_MILLIS
            while (true) {
                val found = try {
                    repository.get(meetingId)
                } catch (e: CancellationException) {
                    throw e
                } catch (_: RecordingError.NotFound) {
                    null
                } catch (e: RecordingError) {
                    // 녹음 기능이 꺼진 서버면 조용히 칸만 비운다. 그 밖의 오류는 알린다
                    val message = if (e is RecordingError.Unavailable) null else e.message
                    _state.update { it.copy(loading = false, message = message) }
                    val transient = e is RecordingError.Network || (e is RecordingError.Server && e.status >= 500)
                    // 처리 중이던 기록이면 끝날 때까지 간격을 늘려 다시 묻는다. 멈추면 화면이 "처리 중"에 갇힌다
                    if (!transient || _state.value.recording?.status?.inProgress != true) return@launch
                    delay(wait)
                    wait = (wait * 2).coerceAtMost(MAX_RETRY_MILLIS)
                    continue
                }
                wait = POLL_MILLIS
                _state.update { it.copy(recording = found, loading = false, message = null) }
                if (found?.status?.inProgress != true) return@launch
                delay(POLL_MILLIS)
            }
        }
    }

    fun retrySummary() = request {
        val r = repository.retrySummary(meetingId)
        _state.update { it.copy(recording = r) }
        refresh()
    }

    fun deleteRecording() = request {
        repository.delete(meetingId)
        _state.update { it.copy(recording = null, message = "녹음 기록(전체 글과 요약)을 지웠습니다") }
    }

    /**
     * 요약을 회의 요약 칸에 넣는다. 사용자가 쓴 내용은 지우지 않고 뒤에 붙인다.
     * 회의 기록에 남기려면 사용자가 회의 화면의 [저장]을 눌러야 한다.
     */
    fun insertInto(currentSummary: String, setSummary: (String) -> Unit) {
        val summary = _state.value.recording?.summary ?: return
        val message = when (val result = insertSummary(currentSummary, summary)) {
            is SummaryInsert.Changed -> {
                setSummary(result.summary)
                "요약 칸에 넣었습니다. [저장]을 눌러야 회의 기록에 남습니다"
            }
            SummaryInsert.AlreadyThere -> "이미 요약 칸에 들어 있습니다"
            SummaryInsert.TooLong -> "요약 칸이 넘쳐 넣지 못했습니다. 요약 칸을 줄인 뒤 다시 눌러 주세요"
        }
        _state.update { it.copy(message = message) }
    }

    private fun request(block: suspend () -> Unit) {
        if (_state.value.busy) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true, message = null) }
            try {
                block()
            } catch (e: CancellationException) {
                throw e
            } catch (e: RecordingError) {
                _state.update { it.copy(message = e.message) }
            } finally {
                _state.update { it.copy(busy = false) }
            }
        }
    }
}
