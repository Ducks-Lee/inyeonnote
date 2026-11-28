package dev.namecard.app.cards.data

import dev.namecard.app.cards.domain.CardChanges
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardField
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.FieldProblem
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.request.HttpRequestData
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpStatusCode
import io.ktor.http.content.OutgoingContent
import io.ktor.http.headersOf
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.IOException

class ApiCardRepositoryTest {
    private val requests = mutableListOf<HttpRequestData>()

    private fun repository(status: HttpStatusCode, body: String): ApiCardRepository {
        val engine = MockEngine { request ->
            requests += request
            respond(body, status, headersOf(HttpHeaders.ContentType, "application/json"))
        }
        return ApiCardRepository(createApiClient("http://localhost:8000", "dev-user", engine), "http://localhost:8000")
    }

    private val cardJson = """{"id":"c1","name":"김민수","company":"","department":"","title":"","phones":["010-1234-5678"],
        "email":"","address":"","website":"","memo":"","created_at":"2026-11-28T00:00:00Z","updated_at":"2026-11-28T00:00:00Z","version":1}"""

    private suspend inline fun <reified E : CardError> expectError(block: () -> Unit): E {
        try {
            block()
        } catch (e: CardError) {
            if (e is E) return e
            fail("다른 오류: $e")
        }
        fail("오류가 나지 않음")
        throw AssertionError()
    }

    @Test
    fun create_sends_request_key_and_reads_card() = runTest {
        val card = repository(HttpStatusCode.Created, cardJson).create(CardFields(name = "김민수"), "key-1")
        assertEquals("c1", card.id)
        assertEquals(listOf("010-1234-5678"), card.fields.phones)
        assertEquals("key-1", requests.single().headers["Idempotency-Key"])
        assertEquals("/cards", requests.single().url.encodedPath)
        assertEquals("dev-user", requests.single().headers["X-Dev-User"])
    }

    @Test
    fun validation_error_maps_fields_and_phone_index() = runTest {
        val body = """{"error":{"code":"invalid_card","message":"명함 내용이 올바르지 않습니다",
            "fields":[{"field":"email","message":"이메일 모양이 아닙니다"},{"field":"phones[1]","message":"전화번호 모양이 아닙니다"},
            {"field":"phones.2","message":"문자열이어야 합니다"}]}}"""
        val e = expectError<CardError.Invalid> { repository(HttpStatusCode.UnprocessableEntity, body).create(CardFields(), "k") }
        assertEquals(
            listOf(
                FieldProblem("email", null, "이메일 모양이 아닙니다"),
                FieldProblem("phones", 1, "전화번호 모양이 아닙니다"),
                FieldProblem("phones", 2, "문자열이어야 합니다"),
            ),
            e.problems,
        )
    }

    @Test
    fun conflict_and_not_found_have_their_own_errors() = runTest {
        val changed = """{"error":{"code":"card_changed","message":"다른 곳에서 먼저 고쳤습니다","fields":[]}}"""
        expectError<CardError.ChangedElsewhere> {
            repository(HttpStatusCode.Conflict, changed).update("c1", CardChanges(mapOf(CardField.NAME to "a"), null), expectedVersion = 1)
        }
        val missing = """{"error":{"code":"card_not_found","message":"명함을 찾을 수 없습니다","fields":[]}}"""
        expectError<CardError.NotFound> { repository(HttpStatusCode.NotFound, missing).get("c9") }
    }

    @Test
    fun update_sends_only_changed_fields() = runTest {
        repository(HttpStatusCode.OK, cardJson).update("c1", CardChanges(mapOf(CardField.COMPANY to "다라"), listOf("02-123-4567")), expectedVersion = 4)
        val sent = (requests.single().body as OutgoingContent.ByteArrayContent).bytes().decodeToString()
        assertEquals("""{"company":"다라","phones":["02-123-4567"],"version":4}""", sent)
    }

    @Test
    fun connection_failure_becomes_network_error() = runTest {
        val client = createApiClient("http://localhost:8000", "", MockEngine { throw IOException("연결 거부") })
        val e = expectError<CardError.Network> { ApiCardRepository(client, "http://localhost:8000").list() }
        assertTrue(e.cause is IOException)
    }
}
