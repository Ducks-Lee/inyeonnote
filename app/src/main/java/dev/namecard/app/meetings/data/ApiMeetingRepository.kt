package dev.namecard.app.meetings.data

import dev.namecard.app.meetings.domain.Meeting
import dev.namecard.app.meetings.domain.MeetingChanges
import dev.namecard.app.meetings.domain.MeetingDraft
import dev.namecard.app.meetings.domain.MeetingError
import dev.namecard.app.meetings.domain.MeetingProblem
import dev.namecard.app.meetings.domain.MeetingRepository
import io.ktor.client.HttpClient
import io.ktor.client.call.body
import io.ktor.client.request.delete
import io.ktor.client.request.get
import io.ktor.client.request.header
import io.ktor.client.request.parameter
import io.ktor.client.request.patch
import io.ktor.client.request.post
import io.ktor.client.request.setBody
import io.ktor.client.statement.HttpResponse
import io.ktor.http.ContentType
import io.ktor.http.contentType
import io.ktor.http.isSuccess
import kotlinx.coroutines.CancellationException
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.time.OffsetDateTime

// 데이터 계층: 서버의 /meetings 주소로 회의 기록 저장소를 구현한다. HTTP 클라이언트(로그인 토큰 포함)는 shared/ApiClient.kt가 만든다.

@Serializable
internal data class MeetingDto(
    val id: String,
    val title: String,
    @SerialName("starts_at") val startsAt: String,
    @SerialName("ends_at") val endsAt: String,
    @SerialName("time_zone") val timeZone: String,
    val body: String = "",
    val summary: String = "",
    @SerialName("attendee_ids") val attendeeIds: List<String> = emptyList(),
    val version: Int,
) {
    fun toDomain() = Meeting(
        id = id,
        title = title,
        startsAt = OffsetDateTime.parse(startsAt).toInstant(),
        endsAt = OffsetDateTime.parse(endsAt).toInstant(),
        timeZone = timeZone,
        body = body,
        summary = summary,
        attendeeIds = attendeeIds,
        version = version,
    )
}

@Serializable
internal data class MeetingInDto(
    val title: String,
    @SerialName("starts_at") val startsAt: String,
    @SerialName("ends_at") val endsAt: String,
    @SerialName("time_zone") val timeZone: String,
    val body: String,
    val summary: String,
    @SerialName("attendee_ids") val attendeeIds: List<String>,
) {
    companion object {
        // 시각은 UTC("Z")로 보낸다. 서버는 시간대가 붙은 시각만 받는다
        fun of(d: MeetingDraft) = MeetingInDto(
            d.title, d.startsAt.toString(), d.endsAt.toString(), d.timeZone, d.body, d.summary, d.attendeeIds,
        )
    }
}

@Serializable
private data class ErrorDto(val error: ErrorBodyDto)

@Serializable
private data class ErrorBodyDto(val code: String, val message: String, val fields: List<FieldErrorDto> = emptyList())

@Serializable
private data class FieldErrorDto(val field: String, val message: String)

class ApiMeetingRepository(private val client: HttpClient, private val baseUrl: String) : MeetingRepository {

    override suspend fun list(cardId: String?): List<Meeting> =
        send { client.get("meetings") { cardId?.let { parameter("card_id", it) } } }
            .read<List<MeetingDto>>().map { it.toDomain() }

    override suspend fun get(id: String): Meeting = send { client.get("meetings/$id") }.read<MeetingDto>().toDomain()

    override suspend fun create(draft: MeetingDraft, requestKey: String): Meeting = send {
        client.post("meetings") {
            header("Idempotency-Key", requestKey)
            contentType(ContentType.Application.Json)
            setBody(MeetingInDto.of(draft))
        }
    }.read<MeetingDto>().toDomain()

    override suspend fun update(id: String, changes: MeetingChanges, expectedVersion: Int): Meeting = send {
        client.patch("meetings/$id") {
            contentType(ContentType.Application.Json)
            setBody(changes.toJson(expectedVersion))
        }
    }.read<MeetingDto>().toDomain()

    override suspend fun delete(id: String) {
        send { client.delete("meetings/$id") }
    }

    /** 요청을 보내고, 실패는 모두 MeetingError로 바꾼다. 코루틴 취소는 그대로 넘긴다. */
    private suspend fun send(request: suspend () -> HttpResponse): HttpResponse {
        if (baseUrl.isBlank()) throw MeetingError.Server(0, "서버 주소가 설정되지 않았습니다")
        val response = try {
            request()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            throw MeetingError.Network(e)
        }
        if (!response.status.isSuccess()) throw errorOf(response)
        return response
    }

    private suspend inline fun <reified T> HttpResponse.read(): T = try {
        body<T>()
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        throw MeetingError.Server(status.value, "서버 응답을 읽지 못했습니다")
    }

    private suspend fun errorOf(response: HttpResponse): MeetingError {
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
            status == 422 -> MeetingError.Invalid(body?.fields.orEmpty().map { MeetingProblem(it.field, it.message) }, message)
            status == 409 && body?.code == "meeting_changed" -> MeetingError.ChangedElsewhere(message)
            status == 404 -> MeetingError.NotFound(message)
            status == 410 -> MeetingError.Gone(message)
            else -> MeetingError.Server(status, message)
        }
    }
}

// 보낸 칸만 바꾼다. version: 서버는 이 판 번호가 지금 판 번호와 다르면 409로 거절한다
internal fun MeetingChanges.toJson(version: Int): JsonObject {
    val map = mutableMapOf<String, JsonElement>("version" to JsonPrimitive(version))
    title?.let { map["title"] = JsonPrimitive(it) }
    startsAt?.let { map["starts_at"] = JsonPrimitive(it.toString()) }
    endsAt?.let { map["ends_at"] = JsonPrimitive(it.toString()) }
    timeZone?.let { map["time_zone"] = JsonPrimitive(it) }
    body?.let { map["body"] = JsonPrimitive(it) }
    summary?.let { map["summary"] = JsonPrimitive(it) }
    attendeeIds?.let { ids -> map["attendee_ids"] = JsonArray(ids.map { JsonPrimitive(it) }) }
    return JsonObject(map)
}
