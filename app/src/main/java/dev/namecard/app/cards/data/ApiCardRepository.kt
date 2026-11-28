package dev.namecard.app.cards.data

import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardChanges
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.CardPhotoData
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.CardScanner
import dev.namecard.app.cards.domain.ScannedCard
import dev.namecard.app.cards.domain.FieldProblem
import dev.namecard.app.cards.domain.MergeCandidate
import dev.namecard.app.cards.domain.MergeRecord
import dev.namecard.app.cards.domain.MergeRequest
import dev.namecard.app.cards.domain.MergeResult
import dev.namecard.app.cards.domain.UndoResult
import dev.namecard.app.cards.domain.Note
import dev.namecard.app.cards.domain.NoteDraft
import dev.namecard.app.cards.domain.NoteSource
import io.ktor.client.HttpClient
import io.ktor.client.call.body
import io.ktor.client.request.HttpRequestBuilder
import io.ktor.client.request.delete
import io.ktor.client.request.get
import io.ktor.client.request.header
import io.ktor.client.request.patch
import io.ktor.client.request.post
import io.ktor.client.request.put
import io.ktor.client.request.setBody
import io.ktor.client.statement.HttpResponse
import io.ktor.http.content.ByteArrayContent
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

// 데이터 계층: 서버의 /cards 주소로 명함 저장소를 구현한다. HTTP 클라이언트(로그인 토큰 포함)는 shared/ApiClient.kt가 만든다.

@Serializable
internal data class NoteDto(
    val id: String,
    val text: String,
    val source: String = "typed",
    @SerialName("created_at") val createdAt: String,
    @SerialName("updated_at") val updatedAt: String,
    val version: Int,
) {
    // 서버는 시각을 ISO 8601(UTC)로 보낸다. "Z"와 "+00:00" 두 모양을 모두 받는다.
    fun toDomain() = Note(
        id = id,
        text = text,
        source = NoteSource.of(source),
        createdAt = OffsetDateTime.parse(createdAt).toInstant(),
        updatedAt = OffsetDateTime.parse(updatedAt).toInstant(),
        version = version,
    )
}

@Serializable
internal data class NoteInDto(val text: String, val source: String) {
    companion object {
        fun of(d: NoteDraft) = NoteInDto(d.text, d.source.key)
    }
}

@Serializable
internal data class NotePatchDto(val text: String, val version: Int)

@Serializable
internal data class CardDto(
    val id: String,
    val name: String = "",
    val company: String = "",
    val department: String = "",
    val title: String = "",
    val phones: List<String> = emptyList(),
    val email: String = "",
    val address: String = "",
    val website: String = "",
    val notes: List<NoteDto> = emptyList(),
    val version: Int,
    @SerialName("created_at") val createdAt: String? = null,
    @SerialName("photo_id") val photoId: String? = null,
) {
    fun toDomain() = Card(
        id = id,
        fields = CardFields(name, company, department, title, phones, email, address, website),
        version = version,
        notes = notes.map { it.toDomain() },
        createdAt = createdAt?.let { OffsetDateTime.parse(it).toInstant() },
        photoId = photoId,
    )
}

@Serializable
internal data class CardPhotoDto(@SerialName("photo_id") val photoId: String? = null)

@Serializable
internal data class CandidateDto(val card: CardDto, val strength: String, val reasons: List<String> = emptyList()) {
    fun toDomain() = MergeCandidate(card.toDomain(), strong = strength == "strong", reasons = reasons)
}

@Serializable
internal data class MergeInDto(
    @SerialName("first_id") val firstId: String,
    @SerialName("first_version") val firstVersion: Int,
    @SerialName("second_id") val secondId: String,
    @SerialName("second_version") val secondVersion: Int,
    val choices: Map<String, String>,
    val phones: List<String>? = null,
) {
    companion object {
        fun of(r: MergeRequest) = MergeInDto(
            r.firstId, r.firstVersion, r.secondId, r.secondVersion,
            r.choices.entries.associate { (field, side) -> field.key to side.key },
            r.phones,
        )
    }
}

@Serializable
internal data class MergeOutDto(
    val card: CardDto,
    @SerialName("merge_id") val mergeId: String,
    @SerialName("undo_until") val undoUntil: String,
) {
    fun toDomain() = MergeResult(card.toDomain(), mergeId, OffsetDateTime.parse(undoUntil).toInstant())
}

@Serializable
internal data class UndoOutDto(
    val target: CardDto,
    val restored: CardDto,
    @SerialName("target_fields_restored") val targetFieldsRestored: Boolean,
) {
    fun toDomain() = UndoResult(target.toDomain(), restored.toDomain(), targetFieldsRestored)
}

@Serializable
internal data class MergeRecordDto(
    @SerialName("merge_id") val mergeId: String,
    @SerialName("source_name") val sourceName: String = "",
    @SerialName("created_at") val createdAt: String,
    @SerialName("undo_until") val undoUntil: String,
) {
    fun toDomain() = MergeRecord(
        mergeId, sourceName, OffsetDateTime.parse(createdAt).toInstant(), OffsetDateTime.parse(undoUntil).toInstant(),
    )
}

@Serializable
internal data class CardInDto(
    val name: String,
    val company: String,
    val department: String,
    val title: String,
    val phones: List<String>,
    val email: String,
    val address: String,
    val website: String,
    val notes: List<NoteInDto>,
) {
    companion object {
        fun of(f: CardFields, notes: List<NoteDraft>) = CardInDto(
            f.name, f.company, f.department, f.title, f.phones, f.email, f.address, f.website, notes.map { NoteInDto.of(it) },
        )
    }
}

@Serializable
internal data class ScanFieldsDto(
    val name: String = "",
    val company: String = "",
    val department: String = "",
    val title: String = "",
    val phones: List<String> = emptyList(),
    val email: String = "",
    val address: String = "",
    val website: String = "",
)

@Serializable
internal data class ScanOutDto(
    @SerialName("scan_id") val scanId: String,
    val card: ScanFieldsDto,
    val handwriting: String = "",
    val other: String = "",
    val reused: Boolean = false,
) {
    fun toDomain() = ScannedCard(
        scanId,
        with(card) { CardFields(name, company, department, title, phones, email, address, website) },
        handwriting,
        other,
        reused,
    )
}

// 서버의 모든 오류 응답 모양: {"error": {"code", "message", "fields": [{"field", "message"}]}}
@Serializable
internal data class ErrorDto(val error: ErrorBodyDto)

@Serializable
internal data class ErrorBodyDto(val code: String, val message: String, val fields: List<FieldErrorDto> = emptyList())

@Serializable
internal data class FieldErrorDto(val field: String, val message: String)

class ApiCardRepository(private val client: HttpClient, private val baseUrl: String) : CardRepository, CardScanner {

    override suspend fun list(): List<Card> = send { client.get("cards") }.read<List<CardDto>>().map { it.toDomain() }

    override suspend fun get(id: String): Card = send { client.get("cards/$id") }.read<CardDto>().toDomain()

    override suspend fun create(fields: CardFields, notes: List<NoteDraft>, requestKey: String): Card = send {
        client.post("cards") {
            header("Idempotency-Key", requestKey)
            jsonBody(CardInDto.of(fields, notes))
        }
    }.read<CardDto>().toDomain()

    override suspend fun update(id: String, changes: CardChanges, expectedVersion: Int): Card = send {
        client.patch("cards/$id") { jsonBody(changes.toJson(expectedVersion)) }
    }.read<CardDto>().toDomain()

    override suspend fun delete(id: String) {
        send { client.delete("cards/$id") }
    }

    override suspend fun addNote(cardId: String, draft: NoteDraft, requestKey: String): Note = send {
        client.post("cards/$cardId/notes") {
            header("Idempotency-Key", requestKey)
            jsonBody(NoteInDto.of(draft))
        }
    }.read<NoteDto>().toDomain()

    override suspend fun updateNote(cardId: String, noteId: String, text: String, expectedVersion: Int): Note = send {
        client.patch("cards/$cardId/notes/$noteId") { jsonBody(NotePatchDto(text, expectedVersion)) }
    }.read<NoteDto>().toDomain()

    override suspend fun deleteNote(cardId: String, noteId: String) {
        send { client.delete("cards/$cardId/notes/$noteId") }
    }

    override suspend fun mergeCandidates(cardId: String): List<MergeCandidate> =
        send { client.get("cards/$cardId/merge-candidates") }.read<List<CandidateDto>>().map { it.toDomain() }

    override suspend fun merge(request: MergeRequest, requestKey: String): MergeResult = send {
        client.post("cards/merges") {
            header("Idempotency-Key", requestKey)
            jsonBody(MergeInDto.of(request))
        }
    }.read<MergeOutDto>().toDomain()

    override suspend fun undoMerge(mergeId: String, requestKey: String): UndoResult = send {
        client.post("cards/merges/$mergeId/undo") { header("Idempotency-Key", requestKey) }
    }.read<UndoOutDto>().toDomain()

    override suspend fun undoableMerges(cardId: String): List<MergeRecord> =
        send { client.get("cards/$cardId/merges") }.read<List<MergeRecordDto>>().map { it.toDomain() }

    // 사진 바이트를 본문에 그대로 싣는다(여러 부분 양식보다 단순하고 크기가 작다). 같은 바이트를 다시 보내면 서버가 이전 결과를 돌려준다
    override suspend fun scan(jpeg: ByteArray): ScannedCard = send {
        client.post("cards/scans") {
            contentType(ContentType.Image.JPEG)
            setBody(jpeg)
        }
    }.read<ScanOutDto>().toDomain()

    override suspend fun photo(cardId: String): CardPhotoData? {
        if (baseUrl.isBlank()) throw CardError.Server(0, "서버 주소가 설정되지 않았습니다")
        val response = try {
            client.get("cards/$cardId/photo")
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            throw CardError.Network(e)
        }
        if (response.status.value == 404) return null
        if (!response.status.isSuccess()) throw errorOf(response)
        return CardPhotoData(response.headers["X-Photo-Id"], response.read<ByteArray>())
    }

    override suspend fun setPhoto(cardId: String, jpeg: ByteArray): String = send {
        client.put("cards/$cardId/photo") { setBody(ByteArrayContent(jpeg, ContentType.Image.JPEG)) }
    }.read<CardPhotoDto>().photoId ?: throw CardError.Server(200, "서버 응답을 읽지 못했습니다")

    override suspend fun deletePhoto(cardId: String) {
        send { client.delete("cards/$cardId/photo") }
    }

    private inline fun <reified T> HttpRequestBuilder.jsonBody(body: T) {
        contentType(ContentType.Application.Json)
        setBody(body)
    }

    /** 요청을 보내고, 실패는 모두 CardError로 바꾼다. 코루틴 취소는 그대로 넘긴다. */
    private suspend fun send(request: suspend () -> HttpResponse): HttpResponse {
        if (baseUrl.isBlank()) throw CardError.Server(0, "서버 주소가 설정되지 않았습니다")
        val response = try {
            request()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            throw CardError.Network(e)
        }
        if (!response.status.isSuccess()) throw errorOf(response)
        return response
    }

    private suspend inline fun <reified T> HttpResponse.read(): T = try {
        body<T>()
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        throw CardError.Server(status.value, "서버 응답을 읽지 못했습니다")
    }

    private suspend fun errorOf(response: HttpResponse): CardError {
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
            status == 422 -> CardError.Invalid(body?.fields.orEmpty().map { it.toProblem() }, message)
            status == 409 && body?.code in CHANGED_CODES -> CardError.ChangedElsewhere(message)
            status == 409 && body?.code in UNDO_UNAVAILABLE_CODES -> CardError.MergeUndoUnavailable(message)
            status == 404 -> CardError.NotFound(message)
            status == 413 || status == 415 -> CardError.Invalid(emptyList(), message) // 사진이 너무 크거나 형식이 맞지 않음
            else -> CardError.Server(status, message)
        }
    }
}

// 판 번호가 달라 거절된 경우의 오류 코드(명함, 메모)
private val CHANGED_CODES = setOf("card_changed", "note_changed")

// 합치기를 되돌릴 수 없는 경우의 오류 코드(이미 되돌림, 기한이 지남)
private val UNDO_UNAVAILABLE_CODES = setOf("merge_already_undone", "merge_undo_expired", "merge_not_undoable")

// "phones[1]"(명함 검증)과 "phones.1"(요청 형식 검증) 두 모양을 모두 받는다
private val PHONE_FIELD = Regex("""^phones(?:\[(\d+)]|\.(\d+))$""")

internal fun FieldErrorDto.toProblem(): FieldProblem {
    val m = PHONE_FIELD.matchEntire(field)
    if (m != null) {
        val index = (m.groupValues[1].ifEmpty { m.groupValues[2] }).toInt()
        return FieldProblem("phones", index, message)
    }
    return FieldProblem(field, null, message)
}

// version: 서버는 이 판 번호가 지금 판 번호와 다르면 409로 거절한다
internal fun CardChanges.toJson(version: Int): JsonObject {
    val map = text.entries.associate { (field, value) -> field.key to JsonPrimitive(value) }.toMutableMap<String, JsonElement>()
    phones?.let { list -> map["phones"] = JsonArray(list.map { JsonPrimitive(it) }) }
    map["version"] = JsonPrimitive(version)
    return JsonObject(map)
}
