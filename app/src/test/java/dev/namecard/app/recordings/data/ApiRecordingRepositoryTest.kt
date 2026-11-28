package dev.namecard.app.recordings.data

import dev.namecard.app.recordings.domain.RecordingError
import dev.namecard.app.recordings.domain.RecordingStatus
import dev.namecard.app.shared.createApiClient
import io.ktor.client.HttpClient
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
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class ApiRecordingRepositoryTest {
    @get:Rule val folder = TemporaryFolder()
    private val requests = mutableListOf<HttpRequestData>()

    private fun repository(status: HttpStatusCode, body: String): ApiRecordingRepository {
        val engine = MockEngine { request ->
            requests += request
            respond(body, status, headersOf(HttpHeaders.ContentType, "application/json"))
        }
        val client = createApiClient("http://localhost:8000", tokenProvider = { "ncs_test-token" }, onUnauthorized = {}, engine = engine)
        return ApiRecordingRepository(client, "http://localhost:8000")
    }

    private val doneJson = """{"id":"r1","meeting_id":"m1","status":"done","duration_seconds":95,"transcript":"전체 글",
        "summary":"## 핵심 결정","error":"","can_retry_summary":false,"created_at":"2026-12-01T05:00:00Z","updated_at":"2026-12-01T05:01:00Z"}"""

    private val storageRequests = mutableListOf<HttpRequestData>()

    private val uploadJson = """{"upload":{"url":"https://storage.example/recordings/a?X-Goog-Signature=s","method":"PUT",
        "headers":{"Content-Type":"audio/mp4","x-goog-content-length-range":"0,62914560"},"expires_at":"2026-12-01T05:30:00Z"},
        "recording":null}"""

    /** 서버 응답은 주소 끝(…/upload, …/complete)으로 고르고, 저장소 응답은 storageStatus로 정한다. */
    private fun directRepository(
        prepare: String = uploadJson,
        storageStatus: HttpStatusCode = HttpStatusCode.OK,
    ): ApiRecordingRepository {
        val engine = MockEngine { request ->
            requests += request
            val body = if (request.url.encodedPath.endsWith("/upload")) prepare else doneJson.replace("\"done\"", "\"transcribing\"")
            val status = if (request.url.encodedPath.endsWith("/upload")) HttpStatusCode.OK else HttpStatusCode.Accepted
            respond(body, status, headersOf(HttpHeaders.ContentType, "application/json"))
        }
        val storage = HttpClient(MockEngine { request -> storageRequests += request; respond("", storageStatus) })
        val client = createApiClient("http://localhost:8000", tokenProvider = { "ncs_test-token" }, onUnauthorized = {}, engine = engine)
        return ApiRecordingRepository(client, "http://localhost:8000", storage)
    }

    private fun bodyText(request: HttpRequestData): String = String((request.body as OutgoingContent.ByteArrayContent).bytes())

    @Test
    fun upload_prepares_puts_to_storage_and_completes() = runTest {
        val audio = folder.newFile("m1.m4a").apply { writeBytes(byteArrayOf(1, 2, 3)) }
        val r = directRepository().upload("m1", audio, 95, "k-1")
        assertEquals(listOf("/meetings/m1/recording/upload", "/meetings/m1/recording/complete"), requests.map { it.url.encodedPath })
        val prepare = bodyText(requests[0])
        assertTrue(prepare, prepare.contains("\"duration_seconds\":95") && prepare.contains("\"size_bytes\":3"))
        assertTrue(prepare, prepare.contains("\"upload_key\":\"k-1\"") && prepare.contains("\"media_type\":\"audio/mp4\""))
        val put = storageRequests.single()
        assertEquals(HttpMethod.Put, put.method)
        assertEquals("storage.example", put.url.host)
        assertEquals("audio/mp4", put.body.contentType.toString())
        assertEquals(3L, put.body.contentLength)
        assertEquals("0,62914560", put.headers["x-goog-content-length-range"])
        assertNull("저장소에는 로그인 토큰을 보내지 않는다", put.headers[HttpHeaders.Authorization])
        assertTrue(bodyText(requests[1]).contains("\"upload_key\":\"k-1\""))
        assertEquals(RecordingStatus.TRANSCRIBING, r.status)
    }

    @Test
    fun upload_skips_storage_when_server_already_has_it() = runTest {
        val audio = folder.newFile("m1.m4a").apply { writeBytes(byteArrayOf(1, 2, 3)) }
        val r = directRepository(prepare = """{"upload":null,"recording":$doneJson}""").upload("m1", audio, 95, "k-1")
        assertEquals(RecordingStatus.DONE, r.status)
        assertTrue(storageRequests.isEmpty())
        assertEquals(1, requests.size) // 완료 알림도 보내지 않는다
    }

    @Test
    fun storage_errors_map_to_kinds() = runTest {
        val audio = folder.newFile("m1.m4a").apply { writeBytes(byteArrayOf(1, 2, 3)) }
        val cases = listOf(
            HttpStatusCode.Forbidden to RecordingError.Server::class, // 주소 만료: 다시 시도(새 주소)
            HttpStatusCode.BadRequest to RecordingError.Rejected::class,
            HttpStatusCode.ServiceUnavailable to RecordingError.Server::class,
        )
        for ((status, kind) in cases) {
            requests.clear()
            try {
                directRepository(storageStatus = status).upload("m1", audio, 95, "k-1")
                fail("오류가 나야 합니다: $status")
            } catch (e: RecordingError) {
                assertTrue("$status → ${e::class}", kind.isInstance(e))
                if (e is RecordingError.Server) assertTrue("다시 시도할 수 있어야 한다", e.status >= 500)
                assertEquals("완료 알림은 보내지 않는다", 1, requests.size)
            }
        }
    }

    @Test
    fun get_reads_result() = runTest {
        val r = repository(HttpStatusCode.OK, doneJson).get("m1")
        assertEquals(RecordingStatus.DONE, r.status)
        assertEquals("## 핵심 결정", r.summary)
        assertEquals(95, r.durationSeconds)
    }

    @Test
    fun errors_map_to_kinds() = runTest {
        fun err(code: String) = """{"error":{"code":"$code","message":"메시지","fields":[]}}"""
        val cases = listOf(
            Triple(HttpStatusCode.NotFound, err("recording_not_found"), RecordingError.NotFound::class),
            Triple(HttpStatusCode.TooManyRequests, err("usage_limit_exceeded"), RecordingError.LimitExceeded::class),
            Triple(HttpStatusCode.Conflict, err("recording_in_progress"), RecordingError.Conflict::class),
            Triple(HttpStatusCode.ServiceUnavailable, err("recording_unavailable"), RecordingError.Unavailable::class),
            Triple(HttpStatusCode.PayloadTooLarge, err("audio_too_large"), RecordingError.Rejected::class),
            Triple(HttpStatusCode.InternalServerError, "oops", RecordingError.Server::class),
        )
        for ((status, body, kind) in cases) {
            try {
                repository(status, body).get("m1")
                fail("오류가 나야 합니다: $status")
            } catch (e: RecordingError) {
                assertTrue("$status → ${e::class}", kind.isInstance(e))
            }
        }
    }
}
