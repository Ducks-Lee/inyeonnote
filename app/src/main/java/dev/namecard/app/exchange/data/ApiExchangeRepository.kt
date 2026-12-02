package dev.namecard.app.exchange.data

import dev.namecard.app.exchange.domain.CardContent
import dev.namecard.app.exchange.domain.CardField
import dev.namecard.app.exchange.domain.CardPreview
import dev.namecard.app.exchange.domain.ExchangeChannel
import dev.namecard.app.exchange.domain.ExchangeError
import dev.namecard.app.exchange.domain.ExchangeRepository
import dev.namecard.app.exchange.domain.IncomingRequest
import dev.namecard.app.exchange.domain.MyCard
import dev.namecard.app.exchange.domain.PHOTO_WIRE
import dev.namecard.app.exchange.domain.SentExchange
import io.ktor.client.HttpClient
import io.ktor.client.call.body
import io.ktor.client.request.delete
import io.ktor.client.request.get
import io.ktor.client.request.post
import io.ktor.client.request.put
import io.ktor.client.request.setBody
import io.ktor.client.statement.HttpResponse
import io.ktor.http.ContentType
import io.ktor.http.content.ByteArrayContent
import io.ktor.http.contentType
import io.ktor.http.isSuccess
import kotlinx.coroutines.CancellationException
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

// 데이터 계층: 서버의 /me/card(사진은 /me/card/photo), /exchanges 주소로 명함 교환 저장소를 구현한다.
// 웹 명함 주소 값은 경로가 아니라 본문에 싣는다(서버 접속 기록에 남지 않게).

@Serializable
internal data class CardContentDto(
    val name: String = "",
    val company: String = "",
    val department: String = "",
    val title: String = "",
    val phones: List<String> = emptyList(),
    val email: String = "",
    val address: String = "",
    val website: String = "",
    val career: String = "",
    val interests: String = "",
) {
    fun toDomain() = CardContent(name, company, department, title, phones, email, address, website, career, interests)

    companion object {
        fun of(c: CardContent) = CardContentDto(
            c.name, c.company, c.department, c.title, c.phones, c.email, c.address, c.website, c.career, c.interests,
        )
    }
}

@Serializable
internal data class MyCardDto(
    val card: CardContentDto,
    @SerialName("public_fields") val publicFields: List<String>,
    @SerialName("public_card") val publicCard: CardContentDto,
    @SerialName("link_token") val linkToken: String,
    val version: Int,
    @SerialName("photo_id") val photoId: String? = null,
) {
    fun toDomain() = MyCard(
        card.toDomain(), publicFields.mapNotNull { CardField.of(it) }.toSet(), publicCard.toDomain(), linkToken, version,
        photoId, PHOTO_WIRE in publicFields,
    )
}

@Serializable
internal data class MyCardInDto(
    val name: String,
    val company: String,
    val department: String,
    val title: String,
    val phones: List<String>,
    val email: String,
    val address: String,
    val website: String,
    val career: String,
    val interests: String,
    @SerialName("public_fields") val publicFields: List<String>,
    @SerialName("expected_version") val expectedVersion: Int? = null,
)

@Serializable
internal data class TokenDto(val token: String)

@Serializable
internal data class ExchangeInDto(val token: String, val channel: String)

@Serializable
internal data class PreviewDto(
    val card: CardContentDto,
    @SerialName("is_me") val isMe: Boolean = false,
    @SerialName("has_photo") val hasPhoto: Boolean = false,
)

@Serializable
internal data class IncomingDto(
    val id: String,
    @SerialName("requester_card") val requesterCard: CardContentDto,
    val channel: String = "qr",
    @SerialName("created_at") val createdAt: String = "",
    @SerialName("expires_at") val expiresAt: String = "",
    @SerialName("has_photo") val hasPhoto: Boolean = false,
) {
    fun toDomain() = IncomingRequest(id, requesterCard.toDomain(), channel, createdAt, expiresAt, hasPhoto)
}

@Serializable
internal data class IncomingListDto(val count: Int = 0, val requests: List<IncomingDto> = emptyList())

@Serializable
internal data class ApproveInDto(@SerialName("expires_at") val expiresAt: String? = null)

@Serializable
internal data class ApproveDto(@SerialName("card_id") val cardId: String)

@Serializable
internal data class RequestDto(val id: String = "", val status: String = "", @SerialName("card_id") val cardId: String? = null)

@Serializable
private data class ErrorDto(val error: ErrorBodyDto)

@Serializable
private data class ErrorBodyDto(val code: String, val message: String)

class ApiExchangeRepository(private val client: HttpClient, private val baseUrl: String) : ExchangeRepository {

    override suspend fun myCard(): MyCard? {
        val response = request { client.get("me/card") }
        if (response.status.value == 404) return null
        return check(response).read<MyCardDto>().toDomain()
    }

    override suspend fun saveMyCard(
        content: CardContent,
        publicFields: Set<CardField>,
        expectedVersion: Int?,
        photoPublic: Boolean,
    ): MyCard {
        val c = content
        val public = CardField.entries.filter { it in publicFields }.map { it.wire } + listOfNotNull(PHOTO_WIRE.takeIf { photoPublic })
        val body = MyCardInDto(
            c.name, c.company, c.department, c.title, c.phones, c.email, c.address, c.website, c.career, c.interests,
            public, expectedVersion,
        )
        return send {
            client.put("me/card") {
                contentType(ContentType.Application.Json)
                setBody(body)
            }
        }.read<MyCardDto>().toDomain()
    }

    override suspend fun myPhoto(): ByteArray? = photoOrNull { client.get("me/card/photo") }

    override suspend fun uploadPhoto(jpeg: ByteArray): MyCard = send {
        client.put("me/card/photo") { setBody(ByteArrayContent(jpeg, ContentType.Image.JPEG)) }
    }.read<MyCardDto>().toDomain()

    override suspend fun deletePhoto(): MyCard = send { client.delete("me/card/photo") }.read<MyCardDto>().toDomain()

    override suspend fun previewPhoto(token: String): ByteArray? = photoOrNull {
        client.post("exchanges/preview/photo") {
            contentType(ContentType.Application.Json)
            setBody(TokenDto(token))
        }
    }

    override suspend fun requesterPhoto(requestId: String): ByteArray? = photoOrNull { client.get("exchanges/$requestId/photo") }

    /** 사진 받기. 없거나 공개하지 않았으면(404) null. */
    private suspend fun photoOrNull(request: suspend () -> HttpResponse): ByteArray? {
        val response = request(request)
        if (response.status.value == 404) return null
        return check(response).read<ByteArray>()
    }

    override suspend fun renewLink(): MyCard = send { client.post("me/card/link") }.read<MyCardDto>().toDomain()

    override suspend fun preview(token: String): CardPreview = send {
        client.post("exchanges/preview") {
            contentType(ContentType.Application.Json)
            setBody(TokenDto(token))
        }
    }.read<PreviewDto>().let { CardPreview(it.card.toDomain(), it.isMe, it.hasPhoto) }

    override suspend fun requestExchange(token: String, channel: ExchangeChannel): SentExchange = send {
        client.post("exchanges") {
            contentType(ContentType.Application.Json)
            setBody(ExchangeInDto(token, channel.wire))
        }
    }.read<RequestDto>().let { SentExchange(it.id, it.cardId) }

    override suspend fun sentCardId(requestId: String): String? =
        send { client.get("exchanges/outgoing") }.read<List<RequestDto>>()
            .firstOrNull { it.id == requestId && it.status == "approved" }?.cardId

    override suspend fun incoming(): List<IncomingRequest> =
        send { client.get("exchanges/incoming") }.read<IncomingListDto>().requests.map { it.toDomain() }

    override suspend fun approve(requestId: String, seenExpiresAt: String?): String = send {
        client.post("exchanges/$requestId/approve") {
            contentType(ContentType.Application.Json)
            setBody(ApproveInDto(seenExpiresAt?.takeIf { it.isNotBlank() }))
        }
    }.read<ApproveDto>().cardId

    override suspend fun reject(requestId: String) {
        send { client.post("exchanges/$requestId/reject") }
    }

    private suspend fun send(request: suspend () -> HttpResponse): HttpResponse = check(request(request))

    /** 요청을 보낸다. 연결 실패는 Network로 바꾸고, 코루틴 취소는 그대로 넘긴다. */
    private suspend fun request(request: suspend () -> HttpResponse): HttpResponse {
        if (baseUrl.isBlank()) throw ExchangeError.Server(0, "서버 주소가 설정되지 않았습니다")
        return try {
            request()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            throw ExchangeError.Network(e)
        }
    }

    private suspend fun check(response: HttpResponse): HttpResponse {
        if (!response.status.isSuccess()) throw errorOf(response)
        return response
    }

    private suspend inline fun <reified T> HttpResponse.read(): T = try {
        body<T>()
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        throw ExchangeError.Server(status.value, "서버 응답을 읽지 못했습니다")
    }

    private suspend fun errorOf(response: HttpResponse): ExchangeError {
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
            body?.code == "my_card_required" -> ExchangeError.MyCardRequired(message)
            status == 422 || status == 413 || status == 415 -> ExchangeError.Invalid(message)
            status == 404 -> ExchangeError.NotFound(message)
            status == 409 -> ExchangeError.Conflict(body?.code ?: "conflict", message)
            else -> ExchangeError.Server(status, message)
        }
    }
}
