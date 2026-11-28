package dev.namecard.app.cards.data

import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardChanges
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.FieldProblem
import io.ktor.client.HttpClient
import io.ktor.client.call.body
import io.ktor.client.engine.HttpClientEngine
import io.ktor.client.engine.okhttp.OkHttp
import io.ktor.client.plugins.contentnegotiation.ContentNegotiation
import io.ktor.client.plugins.defaultRequest
import io.ktor.client.request.HttpRequestBuilder
import io.ktor.client.request.delete
import io.ktor.client.request.get
import io.ktor.client.request.header
import io.ktor.client.request.patch
import io.ktor.client.request.post
import io.ktor.client.request.setBody
import io.ktor.client.statement.HttpResponse
import io.ktor.http.ContentType
import io.ktor.http.contentType
import io.ktor.http.isSuccess
import io.ktor.serialization.kotlinx.json.json
import kotlinx.coroutines.CancellationException
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

// 데이터 계층: 서버의 /cards 주소로 명함 저장소를 구현한다.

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
    val memo: String = "",
    val version: Int,
) {
    fun toDomain() = Card(id, CardFields(name, company, department, title, phones, email, address, website, memo), version)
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
    val memo: String,
) {
    companion object {
        fun of(f: CardFields) = CardInDto(f.name, f.company, f.department, f.title, f.phones, f.email, f.address, f.website, f.memo)
    }
}

// 서버의 모든 오류 응답 모양: {"error": {"code", "message", "fields": [{"field", "message"}]}}
@Serializable
internal data class ErrorDto(val error: ErrorBodyDto)

@Serializable
internal data class ErrorBodyDto(val code: String, val message: String, val fields: List<FieldErrorDto> = emptyList())

@Serializable
internal data class FieldErrorDto(val field: String, val message: String)

private val json = Json { ignoreUnknownKeys = true }

/**
 * 서버 통신에 쓰는 HTTP 클라이언트.
 * devUser: 구글 로그인을 붙이기 전 임시로 쓰는 개발 서버의 시험 사용자. 디버그 빌드에서만 값이 있다.
 * 구글 로그인을 붙이면 이 헤더 대신 로그인 토큰(Authorization 헤더)을 붙인다.
 */
fun createApiClient(baseUrl: String, devUser: String, engine: HttpClientEngine = OkHttp.create()): HttpClient = HttpClient(engine) {
    install(ContentNegotiation) { json(json) }
    defaultRequest {
        url(baseUrl.trimEnd('/') + "/")
        if (devUser.isNotEmpty()) header("X-Dev-User", devUser)
    }
}

class ApiCardRepository(private val client: HttpClient, private val baseUrl: String) : CardRepository {

    override suspend fun list(): List<Card> = send { client.get("cards") }.read<List<CardDto>>().map { it.toDomain() }

    override suspend fun get(id: String): Card = send { client.get("cards/$id") }.read<CardDto>().toDomain()

    override suspend fun create(fields: CardFields, requestKey: String): Card = send {
        client.post("cards") {
            header("Idempotency-Key", requestKey)
            jsonBody(CardInDto.of(fields))
        }
    }.read<CardDto>().toDomain()

    override suspend fun update(id: String, changes: CardChanges, expectedVersion: Int): Card = send {
        client.patch("cards/$id") { jsonBody(changes.toJson(expectedVersion)) }
    }.read<CardDto>().toDomain()

    override suspend fun delete(id: String) {
        send { client.delete("cards/$id") }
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
            status == 409 && body?.code == "card_changed" -> CardError.ChangedElsewhere(message)
            status == 404 -> CardError.NotFound(message)
            else -> CardError.Server(status, message)
        }
    }
}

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
