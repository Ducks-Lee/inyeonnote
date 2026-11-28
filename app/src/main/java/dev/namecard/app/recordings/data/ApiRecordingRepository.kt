package dev.namecard.app.recordings.data

import dev.namecard.app.recordings.domain.Recording
import dev.namecard.app.recordings.domain.RecordingError
import dev.namecard.app.recordings.domain.RecordingRepository
import dev.namecard.app.recordings.domain.RecordingStatus
import io.ktor.client.HttpClient
import io.ktor.client.call.body
import io.ktor.client.engine.okhttp.OkHttp
import io.ktor.client.request.delete
import io.ktor.client.request.get
import io.ktor.client.request.header
import io.ktor.client.request.post
import io.ktor.client.request.request
import io.ktor.client.request.setBody
import io.ktor.client.statement.HttpResponse
import io.ktor.http.ContentType
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpMethod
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
// 녹음 파일은 서버를 거치지 않고 저장소(운영은 Cloud Storage)로 직접 올린다:
// ① 올리기 준비(서버가 30분짜리 주소를 줌) ② 그 주소로 파일 보내기 ③ 완료 알림(서버가 확인하고 처리 시작).
// 받은 주소는 로그나 오류 문구에 넣지 않는다(주소만 있으면 누구나 그 자리에 파일을 올릴 수 있다).

/** 녹음 파일 형식. 녹음기는 AAC를 m4a 그릇에 담는다. */
private const val AUDIO_TYPE = "audio/mp4"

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
private data class PrepareRequestDto(
    @SerialName("duration_seconds") val durationSeconds: Int,
    @SerialName("size_bytes") val sizeBytes: Long,
    @SerialName("media_type") val mediaType: String,
    @SerialName("upload_key") val uploadKey: String,
)

@Serializable
private data class UploadTargetDto(val url: String, val method: String, val headers: Map<String, String> = emptyMap())

@Serializable
private data class PrepareResponseDto(val upload: UploadTargetDto? = null, val recording: RecordingDto? = null)

@Serializable
private data class CompleteRequestDto(
    @SerialName("duration_seconds") val durationSeconds: Int,
    @SerialName("media_type") val mediaType: String,
    @SerialName("upload_key") val uploadKey: String,
)

@Serializable
private data class ErrorDto(val error: ErrorBodyDto)

@Serializable
private data class ErrorBodyDto(val code: String, val message: String)

/** 녹음 파일을 메모리에 다 올리지 않고 읽으며 보낸다(3시간이면 약 43MB). */
private class FileContent(private val file: File) : OutgoingContent.ReadChannelContent() {
    override val contentType: ContentType = ContentType.parse(AUDIO_TYPE)
    override val contentLength: Long = file.length()
    override fun readFrom(): ByteReadChannel = file.inputStream().toByteReadChannel()
}

/**
 * client: 서버 통신용(로그인 토큰을 붙인다).
 * storageClient: 저장소로 파일을 보낼 때만 쓴다. 로그인 토큰을 저장소에 보내지 않으려고 따로 둔다.
 */
class ApiRecordingRepository(
    private val client: HttpClient,
    private val baseUrl: String,
    private val storageClient: HttpClient = HttpClient(OkHttp),
) : RecordingRepository {

    override suspend fun upload(meetingId: String, audio: File, durationSeconds: Int, uploadKey: String): Recording {
        // ① 올리기 준비. 같은 녹음 번호를 이미 받았으면 주소 대신 그 기록이 온다(앞에서 완료 응답을 못 받은 경우)
        val prepared = send {
            client.post("meetings/$meetingId/recording/upload") {
                contentType(ContentType.Application.Json)
                setBody(PrepareRequestDto(durationSeconds, audio.length(), AUDIO_TYPE, uploadKey))
            }
        }.readAs<PrepareResponseDto>()
        prepared.recording?.let { return it.toDomain() }
        val target = prepared.upload ?: throw RecordingError.Server(0, "서버 응답을 읽지 못했습니다")
        // ② 저장소로 파일 보내기. 끊기면 처음부터 다시 보낸다(이어 올리기는 하지 않는다)
        putToStorage(target, audio)
        // ③ 완료 알림
        return send {
            client.post("meetings/$meetingId/recording/complete") {
                contentType(ContentType.Application.Json)
                setBody(CompleteRequestDto(durationSeconds, AUDIO_TYPE, uploadKey))
            }
        }.read()
    }

    private suspend fun putToStorage(target: UploadTargetDto, audio: File) {
        val response = try {
            storageClient.request(target.url) {
                method = HttpMethod.parse(target.method)
                // 형식(Content-Type)은 파일 내용 쪽에 이미 있다. 나머지 머리글은 서명에 들어 있어 그대로 붙인다
                target.headers.filterKeys { !it.equals(HttpHeaders.ContentType, ignoreCase = true) }
                    .forEach { (name, value) -> header(name, value) }
                setBody(FileContent(audio))
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            throw RecordingError.Network(e)
        }
        val status = response.status.value
        when {
            response.status.isSuccess() -> Unit
            // 주소 유효 시간이 지났거나 서명이 맞지 않음: 다음 시도에서 새 주소를 받아 처음부터 올린다
            status == 403 || status == 401 -> throw RecordingError.Server(503, "올리기 주소가 만료됐습니다. 다시 올립니다")
            status == 413 || status == 400 -> throw RecordingError.Rejected("녹음 파일이 너무 크거나 저장소가 받지 않았습니다")
            else -> throw RecordingError.Server(status, "저장소에 올리지 못했습니다($status)")
        }
    }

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

    private suspend fun HttpResponse.read(): Recording = readAs<RecordingDto>().toDomain()

    private suspend inline fun <reified T> HttpResponse.readAs(): T = try {
        body<T>()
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
