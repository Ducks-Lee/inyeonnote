package dev.namecard.app.exchange.data

import dev.namecard.app.exchange.domain.CardContent
import dev.namecard.app.exchange.domain.CardField
import dev.namecard.app.exchange.domain.ExchangeChannel
import dev.namecard.app.exchange.domain.ExchangeError
import dev.namecard.app.shared.createApiClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.request.HttpRequestData
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpMethod
import io.ktor.http.HttpStatusCode
import io.ktor.http.content.OutgoingContent
import io.ktor.http.headersOf
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class ApiExchangeRepositoryTest {
    private val requests = mutableListOf<HttpRequestData>()
    private val token = "AbCdEfGhIjKlMnOpQrStUvWxYz012345_-xy"

    private fun repository(status: HttpStatusCode, body: String): ApiExchangeRepository {
        val engine = MockEngine { request ->
            requests += request
            respond(body, status, headersOf(HttpHeaders.ContentType, "application/json"))
        }
        val client = createApiClient("http://localhost:8000", tokenProvider = { "ncs_test-token" }, onUnauthorized = {}, engine = engine)
        return ApiExchangeRepository(client, "http://localhost:8000")
    }

    private fun sentBody(): String = (requests.last().body as OutgoingContent.ByteArrayContent).bytes().decodeToString()

    private val myCardJson = """{"card":{"name":"김교환","company":"가나","department":"","title":"과장","phones":["010-0234-5678"],
        "email":"a@example.com","address":"","website":"","career":"","interests":""},
        "public_fields":["name","company","title"],
        "public_card":{"name":"김교환","company":"가나","department":"","title":"과장","phones":[],"email":"","address":"",
        "website":"","career":"","interests":""},"link_token":"$token","web_path":"/c/$token","version":3,
        "updated_at":"2026-12-01T05:00:00Z"}"""

    @Test
    fun my_card_is_parsed_and_missing_is_null() = runTest {
        val card = repository(HttpStatusCode.OK, myCardJson).myCard()!!
        assertEquals(setOf(CardField.NAME, CardField.COMPANY, CardField.TITLE), card.publicFields)
        assertEquals(listOf("010-0234-5678"), card.content.phones)
        assertEquals(emptyList<String>(), card.publicContent.phones)
        assertEquals(3, card.version)
        val none = repository(HttpStatusCode.NotFound, """{"error":{"code":"my_card_not_found","message":"없음","fields":[]}}""")
        assertNull(none.myCard())
    }

    @Test
    fun save_sends_fields_in_order_with_version() = runTest {
        val repo = repository(HttpStatusCode.OK, myCardJson)
        repo.saveMyCard(CardContent(name = "김교환"), setOf(CardField.TITLE, CardField.NAME), 3)
        assertEquals(HttpMethod.Put, requests.last().method)
        assertEquals("/me/card", requests.last().url.encodedPath)
        val body = sentBody()
        assertTrue(body, body.contains(""""public_fields":["name","title"]"""))
        assertTrue(body, body.contains(""""expected_version":3"""))
    }

    @Test
    fun token_goes_in_body_not_path() = runTest {
        val repo = repository(HttpStatusCode.OK, """{"card":{"name":"김"},"is_me":false}""")
        val preview = repo.preview(token)
        assertEquals("김", preview.card.name)
        assertEquals("/exchanges/preview", requests.last().url.encodedPath)
        assertFalse(requests.last().url.toString().contains(token))
        assertTrue(sentBody().contains(token))

        val sent = repository(HttpStatusCode.Created, """{"id":"r1","status":"pending","channel":"nfc","card_id":null}""")
        assertEquals(null, sent.requestExchange(token, ExchangeChannel.NFC))
        assertEquals("/exchanges", requests.last().url.encodedPath)
        assertTrue(sentBody().contains(""""channel":"nfc""""))
        // 상대가 먼저 요청해 두었으면 서버가 바로 교환하고 내 명함 목록에 생긴 명함 번호를 준다
        val mutual = repository(HttpStatusCode.Created, """{"id":"r0","status":"approved","channel":"qr","card_id":"c7"}""")
        assertEquals("c7", mutual.requestExchange(token, ExchangeChannel.LINK))
    }

    @Test
    fun incoming_and_approve() = runTest {
        val list = repository(
            HttpStatusCode.OK,
            """{"count":1,"requests":[{"id":"r1","requester_card":{"name":"이요청","company":"라마"},"channel":"qr",
            "created_at":"2026-12-01T05:00:00Z","expires_at":"2026-12-08T05:00:00Z"}]}""",
        ).incoming()
        assertEquals("이요청", list.single().requesterCard.name)
        val cardId = repository(HttpStatusCode.OK, """{"request":{"id":"r1"},"card_id":"c9"}""")
            .approve("r1", "2026-12-08T05:00:00Z")
        assertEquals("c9", cardId)
        assertEquals("/exchanges/r1/approve", requests.last().url.encodedPath)
        // 화면에서 본 요청의 기한을 보내 그사이 바뀌었는지 서버가 확인하게 한다
        assertTrue(sentBody().contains(""""expires_at":"2026-12-08T05:00:00Z""""))
    }

    @Test
    fun errors_are_mapped() = runTest {
        suspend fun errorOf(status: HttpStatusCode, code: String): ExchangeError = try {
            repository(status, """{"error":{"code":"$code","message":"문장","fields":[]}}""").requestExchange(token, ExchangeChannel.QR)
            fail("예외가 나야 한다")
            throw IllegalStateException()
        } catch (e: ExchangeError) {
            e
        }
        assertTrue(errorOf(HttpStatusCode.Conflict, "my_card_required") is ExchangeError.MyCardRequired)
        assertTrue(errorOf(HttpStatusCode.NotFound, "card_link_not_found") is ExchangeError.NotFound)
        assertTrue(errorOf(HttpStatusCode.UnprocessableEntity, "self_exchange") is ExchangeError.Invalid)
        val conflict = errorOf(HttpStatusCode.Conflict, "exchange_expired")
        assertTrue(conflict is ExchangeError.Conflict && conflict.code == "exchange_expired")
        assertTrue(errorOf(HttpStatusCode.TooManyRequests, "too_many_exchanges") is ExchangeError.Server)
    }
}
