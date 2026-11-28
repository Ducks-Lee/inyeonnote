package dev.namecard.app.recordings.domain

import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.StateFlow
import java.io.File

// 도메인 계층: 회의 녹음 처리 상태, 서버 저장소 약속, 요약을 회의 요약 칸에 넣는 규칙, 화면 문구.

/** 녹음 최대 길이 3시간(결정 기록 009). 넘으면 녹음을 자동으로 멈춘다. */
const val MAX_RECORDING_SECONDS = 3 * 60 * 60

/** 회의 기록의 요약 칸 최대 길이(서버 meetings 표와 같음). */
const val MEETING_SUMMARY_MAX = 5000

/** 서버가 알려 주는 처리 상태. "올리는 중"은 앱만 아는 상태라 화면 상태에서 따로 다룬다. */
enum class RecordingStatus(val wire: String) {
    TRANSCRIBING("transcribing"),
    SUMMARIZING("summarizing"),
    DONE("done"),
    FAILED("failed"),
    ;

    val inProgress: Boolean get() = this == TRANSCRIBING || this == SUMMARIZING

    companion object {
        fun of(wire: String): RecordingStatus = entries.firstOrNull { it.wire == wire } ?: FAILED
    }
}

data class Recording(
    val meetingId: String,
    val status: RecordingStatus,
    val durationSeconds: Int,
    val transcript: String,
    val summary: String,
    val error: String,
    val canRetrySummary: Boolean,
)

sealed class RecordingError(message: String, cause: Throwable? = null) : Exception(message, cause) {
    /** 이 회의에는 녹음 기록이 없다. */
    class NotFound(message: String) : RecordingError(message)

    /** 서버에서 녹음 요약을 쓸 수 없다(설정에서 꺼짐). */
    class Unavailable(message: String) : RecordingError(message)

    /** 이번 달(또는 오늘) 녹음 분량을 다 썼다. */
    class LimitExceeded(message: String) : RecordingError(message)

    /** 처리 중이라 다시 올릴 수 없다, 요약을 다시 할 수 없는 상태 등. */
    class Conflict(message: String) : RecordingError(message)

    /** 파일이 너무 크거나 형식이 맞지 않는다. 다시 보내도 같은 결과다. */
    class Rejected(message: String) : RecordingError(message)

    class Network(cause: Throwable) : RecordingError("서버에 연결하지 못했습니다", cause)
    class Server(val status: Int, message: String) : RecordingError(message)
}

interface RecordingRepository {
    /**
     * 녹음 파일을 올린다. 글로 바꾸기와 요약은 서버가 뒤에서 한다.
     * uploadKey는 녹음 한 건마다 만든 번호다. 응답을 못 받아 다시 보내도 서버가 처음 결과를 돌려줘 두 번 차감하지 않는다.
     */
    suspend fun upload(meetingId: String, audio: File, durationSeconds: Int, uploadKey: String): Recording

    /** 처리 상태와 결과. 녹음 기록이 없으면 RecordingError.NotFound. */
    suspend fun get(meetingId: String): Recording

    suspend fun retrySummary(meetingId: String): Recording

    suspend fun delete(meetingId: String)
}

/** 요약을 회의 요약 칸에 넣은 결과. */
sealed interface SummaryInsert {
    data class Changed(val summary: String) : SummaryInsert
    data object AlreadyThere : SummaryInsert
    data object TooLong : SummaryInsert
}

/**
 * 녹음 요약을 회의 요약 칸에 넣는다. 사용자가 쓴 내용을 지우지 않는다.
 * ① 칸이 비었으면 그대로 넣는다 ② 이미 들어 있으면 그대로 둔다 ③ 내용이 있으면 빈 줄 하나를 두고 뒤에 붙인다.
 * 붙인 결과가 칸 최대 길이를 넘으면 넣지 않는다(사용자가 줄인 뒤 다시 넣는다).
 */
fun insertSummary(current: String, recordingSummary: String): SummaryInsert {
    val addition = plainSummary(recordingSummary).trim()
    if (addition.isEmpty() || current.contains(addition)) return SummaryInsert.AlreadyThere
    val merged = if (current.isBlank()) addition else current.trimEnd() + "\n\n" + addition
    return if (merged.length > MEETING_SUMMARY_MAX) SummaryInsert.TooLong else SummaryInsert.Changed(merged)
}

/** 요약 한 줄. 제목 줄(서버 요약의 "## 핵심 결정" 같은 줄)은 표시 기호를 뗀 글과 함께 heading=true다. */
data class SummaryLine(val text: String, val heading: Boolean)

private val HEADING = Regex("""^\s*#{1,6}\s+(.*)$""")

/** 화면에 그릴 요약 줄. 제목은 굵게, 나머지는 그대로 보인다. */
fun summaryLines(summary: String): List<SummaryLine> =
    summary.trim().lines().map { line ->
        HEADING.find(line)?.let { SummaryLine(it.groupValues[1].trim(), heading = true) } ?: SummaryLine(line, heading = false)
    }

/** 회의 요약 칸(일반 글)에 넣을 모양. 제목 줄 "## 핵심 결정"은 "[핵심 결정]"이 된다. */
fun plainSummary(summary: String): String =
    summaryLines(summary).joinToString("\n") { if (it.heading) "[${it.text}]" else it.text }

/** 녹음 시간 표시. 예: 0:05, 12:30, 1:02:03 */
fun elapsedText(seconds: Long): String {
    val h = seconds / 3600
    val m = (seconds % 3600) / 60
    val s = seconds % 60
    return if (h > 0) "%d:%02d:%02d".format(h, m, s) else "%d:%02d".format(m, s)
}

fun statusText(status: RecordingStatus): String = when (status) {
    RecordingStatus.TRANSCRIBING -> "녹음을 글로 바꾸는 중입니다"
    RecordingStatus.SUMMARIZING -> "요약하는 중입니다"
    RecordingStatus.DONE -> "요약이 끝났습니다"
    RecordingStatus.FAILED -> "처리하지 못했습니다"
}

/** 지금 녹음 중인 회의. 녹음은 한 번에 하나만 한다. startedAtMillis는 기기 부팅 뒤 흐른 시간(시계를 바꿔도 안 흔들림). */
data class ActiveRecording(val meetingId: String, val startedAtMillis: Long)

/** 녹음기. 화면을 꺼도 녹음이 이어지도록 앞에서 도는 서비스가 맡는다. */
interface AudioRecorder {
    val active: StateFlow<ActiveRecording?>

    /** 녹음을 시작한다. 다른 회의를 녹음 중이면 아무것도 하지 않는다. */
    fun start(meetingId: String)

    /** 녹음을 멈추고 올리기를 맡긴다. */
    fun stop()
}

/** 녹음 파일 올리기 상태. 앱을 닫아도 올리기는 이어진다. */
sealed interface UploadState {
    data object Idle : UploadState
    data object Uploading : UploadState
    data object Done : UploadState
    data class Failed(val message: String, val canRetry: Boolean) : UploadState
}

interface RecordingUploads {
    fun state(meetingId: String): Flow<UploadState>

    /** 올리지 못하고 남은 녹음 파일을 다시 올린다. */
    fun retry(meetingId: String)

    /** 올리지 못하고 남은 녹음 파일을 지운다. */
    fun discard(meetingId: String)
}
