package dev.namecard.app.cards.data

import dev.namecard.app.cards.domain.CardChanges
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardField
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.FieldProblem
import dev.namecard.app.cards.domain.MergeRequest
import dev.namecard.app.cards.domain.MergeSide
import dev.namecard.app.cards.domain.NoteDraft
import dev.namecard.app.cards.domain.NoteSource
import dev.namecard.app.shared.createApiClient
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
import java.time.Instant

class ApiCardRepositoryTest {
    private val requests = mutableListOf<HttpRequestData>()

    private fun repository(status: HttpStatusCode, body: String): ApiCardRepository {
        val engine = MockEngine { request ->
            requests += request
            respond(body, status, headersOf(HttpHeaders.ContentType, "application/json"))
        }
        val client = createApiClient("http://localhost:8000", tokenProvider = { "ncs_test-token" }, onUnauthorized = {}, engine = engine)
        return ApiCardRepository(client, "http://localhost:8000")
    }

    private val cardJson = """{"id":"c1","name":"김민수","company":"","department":"","title":"","phones":["010-0234-5678"],
        "email":"","address":"","website":"","created_at":"2026-11-28T00:00:00Z","updated_at":"2026-11-28T00:00:00Z","version":1,
        "notes":[{"id":"n1","text":"펜 글씨","source":"handwriting","created_at":"2026-11-28T00:00:00.123456Z",
        "updated_at":"2026-11-28T00:00:00+00:00","version":1}]}"""

    private val noteJson = """{"id":"n2","text":"직접 입력","source":"typed","created_at":"2026-11-28T01:00:00Z",
        "updated_at":"2026-11-28T01:00:00Z","version":3}"""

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
        val card = repository(HttpStatusCode.Created, cardJson)
            .create(CardFields(name = "김민수"), listOf(NoteDraft("첫 메모")), "key-1")
        assertEquals("c1", card.id)
        assertEquals(listOf("010-0234-5678"), card.fields.phones)
        assertEquals(NoteSource.HANDWRITING, card.notes.single().source)
        val sent = (requests.single().body as OutgoingContent.ByteArrayContent).bytes().decodeToString()
        assertTrue(sent, sent.contains(""""notes":[{"text":"첫 메모","source":"typed"}]"""))
        assertEquals("key-1", requests.single().headers["Idempotency-Key"])
        assertEquals("/cards", requests.single().url.encodedPath)
        assertEquals("Bearer ncs_test-token", requests.single().headers["Authorization"])
    }

    @Test
    fun validation_error_maps_fields_and_phone_index() = runTest {
        val body = """{"error":{"code":"invalid_card","message":"명함 내용이 올바르지 않습니다",
            "fields":[{"field":"email","message":"이메일 모양이 아닙니다"},{"field":"phones[1]","message":"전화번호 모양이 아닙니다"},
            {"field":"phones.2","message":"문자열이어야 합니다"}]}}"""
        val e = expectError<CardError.Invalid> { repository(HttpStatusCode.UnprocessableEntity, body).create(CardFields(), emptyList(), "k") }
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
        repository(HttpStatusCode.OK, cardJson).update("c1", CardChanges(mapOf(CardField.COMPANY to "다라"), listOf("02-023-4567")), expectedVersion = 4)
        val sent = (requests.single().body as OutgoingContent.ByteArrayContent).bytes().decodeToString()
        assertEquals("""{"company":"다라","phones":["02-023-4567"],"version":4}""", sent)
    }

    @Test
    fun connection_failure_becomes_network_error() = runTest {
        val client = createApiClient("http://localhost:8000", { null }, {}, MockEngine { throw IOException("연결 거부") })
        val e = expectError<CardError.Network> { ApiCardRepository(client, "http://localhost:8000").list() }
        assertTrue(e.cause is IOException)
    }

    @Test
    fun note_routes_send_key_and_version() = runTest {
        val added = repository(HttpStatusCode.Created, noteJson).addNote("c1", NoteDraft("직접 입력"), "note-key")
        assertEquals("n2", added.id)
        assertEquals(3, added.version)
        assertEquals("/cards/c1/notes", requests.last().url.encodedPath)
        assertEquals("note-key", requests.last().headers["Idempotency-Key"])

        repository(HttpStatusCode.OK, noteJson).updateNote("c1", "n2", "고침", expectedVersion = 3)
        assertEquals("/cards/c1/notes/n2", requests.last().url.encodedPath)
        val sent = (requests.last().body as OutgoingContent.ByteArrayContent).bytes().decodeToString()
        assertEquals("""{"text":"고침","version":3}""", sent)

        val changed = """{"error":{"code":"note_changed","message":"먼저 고쳤습니다","fields":[]}}"""
        expectError<CardError.ChangedElsewhere> {
            repository(HttpStatusCode.Conflict, changed).updateNote("c1", "n2", "x", expectedVersion = 1)
        }
    }

    // --- 같은 사람 명함 합치기 ---

    @Test
    fun merge_sends_versions_choices_and_key_and_reads_result() = runTest {
        val body = """{"card":$cardJson,"merge_id":"m1","undo_until":"2026-12-28T00:00:00Z"}"""
        val result = repository(HttpStatusCode.OK, body).merge(
            MergeRequest("c1", 1, "c2", 4, mapOf(CardField.COMPANY to MergeSide.SECOND), phones = null),
            "merge-key",
        )
        assertEquals("m1", result.mergeId)
        assertEquals(Instant.parse("2026-12-28T00:00:00Z"), result.undoUntil)
        assertEquals(Instant.parse("2026-11-28T00:00:00Z"), result.card.createdAt)
        val sent = (requests.single().body as OutgoingContent.ByteArrayContent).bytes().decodeToString()
        assertTrue(sent, sent.contains(""""first_id":"c1","first_version":1,"second_id":"c2","second_version":4"""))
        assertTrue(sent, sent.contains(""""choices":{"company":"second"}"""))
        assertTrue(sent, !sent.contains("phones") || sent.contains(""""phones":null"""))
        assertEquals("merge-key", requests.single().headers["Idempotency-Key"])
        assertEquals("/cards/merges", requests.single().url.encodedPath)
    }

    @Test
    fun candidates_and_records_are_read() = runTest {
        val candidates = repository(HttpStatusCode.OK, """[{"card":$cardJson,"strength":"strong","reasons":["휴대폰 번호가 같아요"]}]""")
            .mergeCandidates("c9")
        assertTrue(candidates.single().strong)
        assertEquals(listOf("휴대폰 번호가 같아요"), candidates.single().reasons)
        assertEquals("/cards/c9/merge-candidates", requests.last().url.encodedPath)

        val records = repository(
            HttpStatusCode.OK,
            """[{"merge_id":"m1","source_name":"이영희","created_at":"2026-11-28T00:00:00Z","undo_until":"2026-12-28T00:00:00+00:00"}]""",
        ).undoableMerges("c9")
        assertEquals("이영희", records.single().sourceName)
        assertEquals("/cards/c9/merges", requests.last().url.encodedPath)
    }

    @Test
    fun undo_reads_result_and_maps_unavailable_codes() = runTest {
        val ok = """{"target":$cardJson,"restored":$cardJson,"target_fields_restored":false}"""
        val result = repository(HttpStatusCode.OK, ok).undoMerge("m1", "undo-key")
        assertEquals(false, result.targetFieldsRestored)
        assertEquals("/cards/merges/m1/undo", requests.last().url.encodedPath)
        assertEquals("undo-key", requests.last().headers["Idempotency-Key"])

        for (code in listOf("merge_already_undone", "merge_undo_expired")) {
            val body = """{"error":{"code":"$code","message":"되돌릴 수 없음"}}"""
            expectError<CardError.MergeUndoUnavailable> { repository(HttpStatusCode.Conflict, body).undoMerge("m1", "k") }
        }
        val gone = """{"error":{"code":"request_result_gone","message":"이미 지움"}}"""
        val e = expectError<CardError.Server> { repository(HttpStatusCode.Gone, gone).undoMerge("m1", "k") }
        assertEquals(410, e.status)
    }

    @Test
    fun scan_sends_jpeg_bytes_and_reads_result() = runTest {
        val body = """{"scan_id":"s1","card":{"name":"김민수","company":"한빛물산","department":"","title":"",
            "phones":["010-0345-6789"],"email":"","address":"","website":""},"handwriting":"11/20 코엑스","other":"F. 1",
            "reused":true}"""
        val jpeg = byteArrayOf(-1, -40, -1, -32, 1, 2)
        val result = repository(HttpStatusCode.OK, body).scan(jpeg)
        assertEquals("s1", result.scanId)
        assertEquals("김민수", result.fields.name)
        assertEquals(listOf("010-0345-6789"), result.fields.phones)
        assertEquals("11/20 코엑스", result.handwriting)
        assertEquals("F. 1", result.other)
        assertTrue(result.reused)
        val request = requests.single()
        assertEquals("/cards/scans", request.url.encodedPath)
        assertEquals("image/jpeg", request.body.contentType.toString())
        assertTrue(jpeg.contentEquals((request.body as OutgoingContent.ByteArrayContent).bytes()))
    }

    @Test
    fun scan_limit_error_keeps_server_message() = runTest {
        val body = """{"error":{"code":"usage_limit_exceeded","message":"오늘 쓸 수 있는 횟수를 다 썼습니다",
            "fields":[{"field":"scope","message":"day"}]}}"""
        val e = expectError<CardError.Server> { repository(HttpStatusCode.TooManyRequests, body).scan(byteArrayOf(1)) }
        assertEquals(429, e.status)
        assertEquals("오늘 쓸 수 있는 횟수를 다 썼습니다", e.message)
    }

    @Test
    fun photo_routes_send_jpeg_and_map_errors() = runTest {
        val put = repository(HttpStatusCode.OK, """{"photo_id":"ph1"}""")
        assertEquals("ph1", put.setPhoto("c1", byteArrayOf(1, 2, 3)))
        val sent = requests.last()
        assertEquals("PUT", sent.method.value)
        assertTrue(sent.url.encodedPath.endsWith("/cards/c1/photo"))
        assertEquals("image/jpeg", sent.body.contentType.toString())

        val rejected = repository(HttpStatusCode.UnsupportedMediaType, """{"error":{"code":"unsupported_photo","message":"JPEG, PNG, WebP 사진만 올릴 수 있습니다"}}""")
        val e = expectError<CardError.Invalid> { rejected.setPhoto("c1", byteArrayOf(1)) }
        assertEquals("JPEG, PNG, WebP 사진만 올릴 수 있습니다", e.message)

        val image = MockEngine { request ->
            requests += request
            respond(byteArrayOf(9, 8), HttpStatusCode.OK, headersOf(HttpHeaders.ContentType to listOf("image/jpeg"), "X-Photo-Id" to listOf("ph7")))
        }
        val got = ApiCardRepository(createApiClient("http://localhost:8000", tokenProvider = { "t" }, onUnauthorized = {}, engine = image), "http://localhost:8000")
            .photo("c1")
        assertEquals("ph7", got?.photoId)
        assertTrue(got!!.jpeg.contentEquals(byteArrayOf(9, 8)))

        val missing = repository(HttpStatusCode.NotFound, """{"error":{"code":"photo_not_found","message":"사진이 없습니다"}}""")
        assertEquals(null, missing.photo("c1"))

        val withPhoto = repository(HttpStatusCode.OK, cardJson.replace("\"version\":1,", "\"version\":1,\"photo_id\":\"ph9\","))
        assertEquals("ph9", withPhoto.get("c1").photoId)
        assertEquals(null, repository(HttpStatusCode.OK, cardJson).get("c1").photoId)
    }
}
