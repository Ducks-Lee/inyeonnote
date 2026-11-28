package dev.namecard.app.meetings.data

import dev.namecard.app.meetings.domain.MeetingChanges
import dev.namecard.app.meetings.domain.MeetingDraft
import dev.namecard.app.meetings.domain.MeetingError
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
import java.time.Instant

class ApiMeetingRepositoryTest {
    private val requests = mutableListOf<HttpRequestData>()

    private fun repository(status: HttpStatusCode, body: String): ApiMeetingRepository {
        val engine = MockEngine { request ->
            requests += request
            respond(body, status, headersOf(HttpHeaders.ContentType, "application/json"))
        }
        val client = createApiClient("http://localhost:8000", tokenProvider = { "ncs_test-token" }, onUnauthorized = {}, engine = engine)
        return ApiMeetingRepository(client, "http://localhost:8000")
    }

    private val meetingJson = """{"id":"m1","title":"단가 협의","starts_at":"2026-12-01T05:00:00Z","ends_at":"2026-12-01T06:00:00+00:00",
        "time_zone":"Asia/Seoul","body":"견적","summary":"","attendee_ids":["c1","c2"],"created_at":"2026-11-28T00:00:00Z",
        "updated_at":"2026-11-28T00:00:00Z","version":2}"""

    private fun sentBody(): String = (requests.last().body as OutgoingContent.ByteArrayContent).bytes().decodeToString()

    @Test
    fun create_sends_key_and_utc_times() = runTest {
        val repo = repository(HttpStatusCode.Created, meetingJson)
        val start = Instant.parse("2026-12-01T05:00:00Z")
        val m = repo.create(MeetingDraft("단가 협의", start, start.plusSeconds(3600), "Asia/Seoul", attendeeIds = listOf("c1")), "key-1")
        assertEquals("key-1", requests.last().headers["Idempotency-Key"])
        assertTrue(sentBody().contains("\"starts_at\":\"2026-12-01T05:00:00Z\""))
        assertEquals(listOf("c1", "c2"), m.attendeeIds)
        assertEquals(Instant.parse("2026-12-01T06:00:00Z"), m.endsAt)
        assertEquals(2, m.version)
    }

    @Test
    fun list_by_card_sends_parameter() = runTest {
        val repo = repository(HttpStatusCode.OK, "[$meetingJson]")
        assertEquals(1, repo.list("c1").size)
        assertEquals("c1", requests.last().url.parameters["card_id"])
    }

    @Test
    fun update_sends_only_changed_fields_with_version() = runTest {
        val repo = repository(HttpStatusCode.OK, meetingJson)
        repo.update("m1", MeetingChanges(summary = "요약", attendeeIds = listOf("c2")), expectedVersion = 1)
        assertEquals("""{"version":1,"summary":"요약","attendee_ids":["c2"]}""", sentBody())
    }

    @Test
    fun maps_errors() = runTest {
        suspend fun errorFor(status: HttpStatusCode, code: String): MeetingError {
            try {
                repository(status, """{"error":{"code":"$code","message":"메시지","fields":[{"field":"title","message":"제목"}]}}""").get("m1")
            } catch (e: MeetingError) {
                return e
            }
            fail("오류가 나지 않음")
            throw AssertionError()
        }
        val invalid = errorFor(HttpStatusCode.UnprocessableEntity, "invalid_meeting") as MeetingError.Invalid
        assertEquals("title", invalid.problems.single().field)
        assertTrue(errorFor(HttpStatusCode.Conflict, "meeting_changed") is MeetingError.ChangedElsewhere)
        assertTrue(errorFor(HttpStatusCode.Conflict, "idempotency_conflict") is MeetingError.Server)
        assertTrue(errorFor(HttpStatusCode.NotFound, "meeting_not_found") is MeetingError.NotFound)
        assertTrue(errorFor(HttpStatusCode.Gone, "request_result_gone") is MeetingError.Gone)
    }
}
