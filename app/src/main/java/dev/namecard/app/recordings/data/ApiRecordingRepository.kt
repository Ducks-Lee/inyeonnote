package dev.namecard.app.recordings.data

import dev.namecard.app.recordings.domain.Recording
import dev.namecard.app.recordings.domain.RecordingError
import dev.namecard.app.recordings.domain.RecordingRepository
import dev.namecard.app.recordings.domain.RecordingStatus
import io.ktor.client.HttpClient
import io.ktor.client.call.body
import io.ktor.client.request.delete
import io.ktor.client.request.get
import io.ktor.client.request.parameter
import io.ktor.client.request.post
import io.ktor.client.request.setBody
import io.ktor.client.statement.HttpResponse
import io.ktor.http.ContentType
import io.ktor.http.contentType
import io.ktor.http.isSuccess
import io.ktor.http.content.OutgoingContent
import io.ktor.utils.io.ByteReadChannel
import io.ktor.utils.io.jvm.javaio.toByteReadChannel
import kotlinx.coroutines.CancellationException
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import java.io.File

// 데이터 계층: 서버의 /meetings/{회의 번호}/recording 주소로 녹음 저장소를 구현한다.

@Serializable
internal data class RecordingDto(
    @SerialName("meeting_id") val meetingId: String,
    val status: String,
    @SerialName("duration_seconds") val durationSeconds: Int = 0,
    val transcript: String = "",
    val summary: String = "",
    val error: String = "",
    @SerialName("can_retry_summary") val canRetrySummary: Boolean = false,
) {
    fun toDomain() = Recording(meetingId, RecordingStatus.of(status), durationSeconds, transcript, summary, error, canRetrySummary)
}

@Serializable
private data class ErrorDto(val error: ErrorBodyDto)

@Serializable
private data class ErrorBodyDto(val code: String, val message: String)

/** 녹음 파일을 메모리에 다 올리지 않고 읽으며 보낸다(3시간이면 약 43MB). */
private class FileContent(private val file: File) : OutgoingContent.ReadChannelContent() {
    override val contentType: ContentType = ContentType("audio", "mp4")
    override val contentLength: Long = file.length()
    override fun readFrom(): ByteReadChannel = file.inputStream().toByteReadChannel()
}

class ApiRecordingRepository(private val client: HttpClient, private val baseUrl: String) : RecordingRepository {

    override suspend fun upload(meetingId: String, audio: File, durationSeconds: Int, uploadKey: String): Recording = send {
        client.post("meetings/$meetingId/recording") {
            parameter("duration_seconds", durationSeconds)
            parameter("upload_key", uploadKey)
            setBody(FileContent(audio))
        }
    }.read()

    override suspend fun get(meetingId: String): Recording = send { client.get("meetings/$meetingId/recording") }.read()

    override suspend fun retrySummary(meetingId: String): Recording =
        send { client.post("meetings/$meetingId/recording/summary") { contentType(ContentType.Application.Json) } }.read()

    override suspend fun delete(meetingId: String) {
        send { client.delete("meetings/$meetingId/recording") }
    }

    private suspend fun send(request: suspend () -> HttpResponse): HttpResponse {
        if (baseUrl.isBlank()) throw RecordingError.Server(0, "서버 주소가 설정되지 않았습니다")
        val response = try {
            request()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            throw RecordingError.Network(e)
        }
        if (!response.status.isSuccess()) throw errorOf(response)
        return response
    }

    private suspend fun HttpResponse.read(): Recording = try {
        body<RecordingDto>().toDomain()
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        throw RecordingError.Server(status.value, "서버 응답을 읽지 못했습니다")
    }

    private suspend fun errorOf(response: HttpResponse): RecordingError {
        val status = response.status.value
        val body = try {
            response.body<ErrorDto>().error
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            null
        }
        val message = body?.message ?: "서버 오류($status)"
        return when {
            status == 404 -> RecordingError.NotFound(message)
            status == 429 -> RecordingError.LimitExceeded(message)
            status == 409 -> RecordingError.Conflict(message)
            status == 503 && body?.code == "recording_unavailable" -> RecordingError.Unavailable(message)
            status == 413 || status == 415 || status == 422 -> RecordingError.Rejected(message)
            else -> RecordingError.Server(status, message)
        }
    }
}
