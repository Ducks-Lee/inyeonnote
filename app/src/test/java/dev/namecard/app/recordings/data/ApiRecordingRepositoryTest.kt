package dev.namecard.app.recordings.data

import dev.namecard.app.recordings.domain.RecordingError
import dev.namecard.app.recordings.domain.RecordingStatus
import dev.namecard.app.shared.createApiClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.request.HttpRequestData
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpMethod
import io.ktor.http.HttpStatusCode
import io.ktor.http.headersOf
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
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

    @Test
    fun upload_sends_audio_with_duration() = runTest {
        val audio = folder.newFile("m1.m4a").apply { writeBytes(byteArrayOf(1, 2, 3)) }
        val r = repository(HttpStatusCode.Accepted, doneJson.replace("\"done\"", "\"transcribing\"")).upload("m1", audio, 95, "k-1")
        val sent = requests.last()
        assertEquals(HttpMethod.Post, sent.method)
        assertEquals("/meetings/m1/recording", sent.url.encodedPath)
        assertEquals("95", sent.url.parameters["duration_seconds"])
        assertEquals("k-1", sent.url.parameters["upload_key"])
        assertEquals("audio/mp4", sent.body.contentType.toString())
        assertEquals(3L, sent.body.contentLength)
        assertEquals(RecordingStatus.TRANSCRIBING, r.status)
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
