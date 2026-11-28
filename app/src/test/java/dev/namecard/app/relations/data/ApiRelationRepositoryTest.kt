package dev.namecard.app.relations.data

import dev.namecard.app.relations.domain.ContactChannel
import dev.namecard.app.relations.domain.ContactEntry
import dev.namecard.app.relations.domain.ContactSource
import dev.namecard.app.relations.domain.GroupChange
import dev.namecard.app.relations.domain.NotifySetting
import dev.namecard.app.relations.domain.RelationError
import dev.namecard.app.relations.domain.SettingChange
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
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.time.Duration
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime

class ApiRelationRepositoryTest {
    private val requests = mutableListOf<HttpRequestData>()

    private fun repository(status: HttpStatusCode, body: String): ApiRelationRepository {
        val engine = MockEngine { request ->
            requests += request
            respond(body, status, headersOf(HttpHeaders.ContentType, "application/json"))
        }
        val client = createApiClient("http://localhost:8000", tokenProvider = { "ncs_test-token" }, onUnauthorized = {}, engine = engine)
        return ApiRelationRepository(client, "http://localhost:8000")
    }

    private fun sentBody(): String = (requests.last().body as OutgoingContent.ByteArrayContent).bytes().decodeToString()

    @Test
    fun digest_is_parsed() = runTest {
        val repo = repository(
            HttpStatusCode.OK,
            """{"today":"2026-12-01","preferences":{"enabled":true,"default_interval_days":60,"enabled_on":"2026-11-01"},
            "groups":[{"id":"g1","parent_id":null,"name":"거래처","sort_order":0,"interval_days":30,"notify":"off","card_count":0}],
            "cards":[{"card_id":"c1","name":"김민수","company":"가나","created_on":"2026-10-01","group_ids":["g1"],
            "last_contact_on":null,"setting":{"interval_days":null,"notify":"on","snooze_until":"2026-12-05"}}]}""",
        )
        val d = repo.digest()
        assertEquals(LocalDate.of(2026, 12, 1), d.today)
        assertEquals(60, d.preferences.defaultIntervalDays)
        assertEquals(NotifySetting.OFF, d.groups.single().notify)
        val c = d.cards.single()
        assertEquals(listOf("g1"), c.groupIds)
        assertEquals(NotifySetting.ON, c.setting.notify)
        assertEquals(LocalDate.of(2026, 12, 5), c.setting.snoozeUntil)
    }

    @Test
    fun clearing_settings_sends_null_and_unsent_fields_are_left_out() = runTest {
        val repo = repository(HttpStatusCode.OK, """{"interval_days":null,"notify":"off","snooze_until":null}""")
        repo.updateSetting("c1", SettingChange(clearInterval = true, notify = NotifySetting.OFF, clearSnooze = true))
        assertEquals(HttpMethod.Patch, requests.last().method)
        assertTrue(requests.last().url.encodedPath.endsWith("/relations/cards/c1/setting"))
        assertEquals("""{"interval_days":null,"notify":"off","snooze_until":null}""", sentBody())

        repository(HttpStatusCode.OK, """{"id":"g1","name":"모임","sort_order":0}""").updateGroup("g1", GroupChange(name = "모임"))
        assertEquals("""{"name":"모임"}""", sentBody())
    }

    @Test
    fun many_contacts_are_sent_in_chunks_of_500() = runTest {
        val repo = repository(HttpStatusCode.Created, "[]")
        val entries = (1..501).map {
            ContactEntry(java.util.UUID.randomUUID().toString(), "c$it", LocalDate.of(2026, 12, 1), ContactChannel.NOTICE, ContactSource.NOTICE)
        }
        repo.addContacts(entries)
        assertEquals(2, requests.size)
    }

    @Test
    fun contacts_are_sent_with_phone_made_ids() = runTest {
        val repo = repository(
            HttpStatusCode.Created,
            """[{"id":"11111111-1111-4111-8111-111111111111","card_id":"c1","contacted_on":"2026-12-01","channel":"notice","source":"notice"}]""",
        )
        val logs = repo.addContacts(
            listOf(ContactEntry("11111111-1111-4111-8111-111111111111", "c1", LocalDate.of(2026, 12, 1), ContactChannel.NOTICE, ContactSource.NOTICE)),
        )
        assertTrue(sentBody().contains("\"channel\":\"notice\""))
        assertTrue(sentBody().contains("\"contacted_on\":\"2026-12-01\""))
        assertEquals(ContactChannel.NOTICE, logs.single().channel)
    }

    @Test
    fun errors_become_relation_errors() = runTest {
        val repo = repository(HttpStatusCode.UnprocessableEntity, """{"error":{"code":"invalid_relation","message":"같은 이름의 분류가 이미 있습니다"}}""")
        try {
            repo.addGroup("거래처", null)
            fail("거절돼야 합니다")
        } catch (e: RelationError.Invalid) {
            assertEquals("같은 이름의 분류가 이미 있습니다", e.message)
        }
        try {
            repository(HttpStatusCode.NotFound, """{"error":{"code":"group_not_found","message":"없음"}}""").deleteGroup("g1")
            fail("거절돼야 합니다")
        } catch (_: RelationError.NotFound) {
        }
    }

    @Test
    fun next_check_is_today_or_tomorrow_at_chosen_time() {
        val now = LocalDateTime.of(2026, 12, 1, 8, 30)
        assertEquals(Duration.ofMinutes(30), delayUntil(LocalTime.of(9, 0), now))
        assertEquals(Duration.ofHours(23).plusMinutes(30), delayUntil(LocalTime.of(8, 0), now))
        assertEquals(Duration.ofDays(1), delayUntil(LocalTime.of(8, 30), now))
    }
}
