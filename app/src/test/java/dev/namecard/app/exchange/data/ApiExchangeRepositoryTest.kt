package dev.namecard.app.exchange.data

import dev.namecard.app.exchange.domain.CardContent
import dev.namecard.app.exchange.domain.CardField
import dev.namecard.app.exchange.domain.ExchangeChannel
import dev.namecard.app.exchange.domain.SentExchange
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
        assertTrue(body, body.contains(""""public_fields":["name","title","photo"]"""))
        assertTrue(body, body.contains(""""expected_version":3"""))
    }

    @Test
    fun token_goes_in_body_not_path() = runTest {
        val repo = repository(HttpStatusCode.OK, """{"card":{"name":"김"},"is_me":false,"has_photo":true}""")
        val preview = repo.preview(token)
        assertEquals("김", preview.card.name)
        assertTrue(preview.hasPhoto)
        assertEquals("/exchanges/preview", requests.last().url.encodedPath)
        assertFalse(requests.last().url.toString().contains(token))
        assertTrue(sentBody().contains(token))

        val sent = repository(HttpStatusCode.Created, """{"id":"r1","status":"pending","channel":"nfc","card_id":null}""")
        assertEquals(SentExchange("r1", null), sent.requestExchange(token, ExchangeChannel.NFC))
        assertEquals("/exchanges", requests.last().url.encodedPath)
        assertTrue(sentBody().contains(""""channel":"nfc""""))
        // 상대가 먼저 요청해 두었으면 서버가 바로 교환하고 내 명함 목록에 생긴 명함 번호를 준다
        val mutual = repository(HttpStatusCode.Created, """{"id":"r0","status":"approved","channel":"qr","card_id":"c7"}""")
        assertEquals(SentExchange("r0", "c7"), mutual.requestExchange(token, ExchangeChannel.LINK))
    }

    @Test
    fun sent_card_id_is_read_from_outgoing_list() = runTest {
        val list = """[{"id":"r1","status":"pending","channel":"nfc"},{"id":"r2","status":"approved","channel":"nfc","card_id":"c9"}]"""
        val repo = repository(HttpStatusCode.OK, list)
        assertEquals("c9", repo.sentCardId("r2"))
        assertEquals("/exchanges/outgoing", requests.last().url.encodedPath)
        assertEquals(null, repo.sentCardId("r1")) // 아직 기다리는 중
        assertEquals(null, repo.sentCardId("r3")) // 목록에 없음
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
    private fun photoRepository(status: HttpStatusCode, bytes: ByteArray): ApiExchangeRepository {
        val engine = MockEngine { request ->
            requests += request
            respond(bytes, status, headersOf(HttpHeaders.ContentType, "image/jpeg"))
        }
        val client = createApiClient("http://localhost:8000", tokenProvider = { "ncs_test-token" }, onUnauthorized = {}, engine = engine)
        return ApiExchangeRepository(client, "http://localhost:8000")
    }

    @Test
    fun photo_public_choice_goes_with_public_fields() = runTest {
        val withPhoto = myCardJson.replace(""""public_fields":["name","company","title"]""", """"public_fields":["name","photo"]""")
            .replace(""""version":3""", """"version":3,"photo_id":"p1"""")
        val card = repository(HttpStatusCode.OK, withPhoto).myCard()!!
        assertEquals("p1", card.photoId)
        assertTrue(card.photoPublic)
        assertEquals(setOf(CardField.NAME), card.publicFields)
        val plain = repository(HttpStatusCode.OK, myCardJson).myCard()!!
        assertEquals(null, plain.photoId)
        assertFalse(plain.photoPublic)

        val repo = repository(HttpStatusCode.OK, myCardJson)
        repo.saveMyCard(CardContent(name = "김교환"), setOf(CardField.NAME), 3, photoPublic = true)
        assertTrue(sentBody(), sentBody().contains(""""public_fields":["name","photo"]"""))
        repo.saveMyCard(CardContent(name = "김교환"), setOf(CardField.NAME), 3, photoPublic = false)
        assertTrue(sentBody(), sentBody().contains(""""public_fields":["name"]"""))
    }

    @Test
    fun photo_upload_download_and_missing() = runTest {
        val jpeg = byteArrayOf(0xFF.toByte(), 0xD8.toByte(), 0xFF.toByte(), 1, 2, 3)
        assertTrue(jpeg.contentEquals(photoRepository(HttpStatusCode.OK, jpeg).myPhoto()))
        assertEquals("/me/card/photo", requests.last().url.encodedPath)
        assertNull(repository(HttpStatusCode.NotFound, """{"error":{"code":"photo_not_found","message":"없음","fields":[]}}""").myPhoto())

        repository(HttpStatusCode.OK, myCardJson).uploadPhoto(jpeg)
        assertEquals(HttpMethod.Put, requests.last().method)
        assertEquals("/me/card/photo", requests.last().url.encodedPath)
        val sent = requests.last().body as OutgoingContent.ByteArrayContent
        assertEquals("image/jpeg", sent.contentType.toString())
        assertTrue(jpeg.contentEquals(sent.bytes()))

        repository(HttpStatusCode.OK, myCardJson).deletePhoto()
        assertEquals(HttpMethod.Delete, requests.last().method)

        // 상대 사진도 주소 값은 경로가 아니라 본문에 싣는다
        photoRepository(HttpStatusCode.OK, jpeg).previewPhoto(token)
        assertEquals("/exchanges/preview/photo", requests.last().url.encodedPath)
        assertFalse(requests.last().url.toString().contains(token))
        assertTrue(sentBody().contains(token))
        photoRepository(HttpStatusCode.OK, jpeg).requesterPhoto("r1")
        assertEquals("/exchanges/r1/photo", requests.last().url.encodedPath)
    }

    @Test
    fun too_large_or_wrong_photo_is_invalid() = runTest {
        val error = try {
            repository(HttpStatusCode.UnsupportedMediaType, """{"error":{"code":"unsupported_photo","message":"JPEG만","fields":[]}}""")
                .uploadPhoto(byteArrayOf(1, 2, 3))
            fail("예외가 나야 한다")
            throw IllegalStateException()
        } catch (e: ExchangeError) {
            e
        }
        assertTrue(error is ExchangeError.Invalid)
        assertEquals("JPEG만", error.message)
    }
}
