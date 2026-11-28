package dev.namecard.app.accounts.data

import dev.namecard.app.accounts.domain.AuthError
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

class ApiAuthApiTest {
    private val requests = mutableListOf<HttpRequestData>()

    private fun api(status: HttpStatusCode, body: String): ApiAuthApi {
        val engine = MockEngine { request ->
            requests += request
            respond(body, status, headersOf(HttpHeaders.ContentType, "application/json"))
        }
        return ApiAuthApi(createApiClient("http://localhost:8000", { null }, {}, engine), "http://localhost:8000")
    }

    @Test
    fun nonce_is_read() = runTest {
        assertEquals("abc", api(HttpStatusCode.OK, """{"nonce":"abc","expires_at":"2026-11-28T09:10:00Z"}""").issueNonce())
        assertEquals("/auth/nonce", requests.single().url.encodedPath)
    }

    @Test
    fun login_sends_id_token_and_reads_session() = runTest {
        val body = """{"access_token":"ncs_x","token_type":"bearer","expires_at":"2026-12-28T09:00:00.123456+00:00",
            "user":{"id":"u1","display_name":"홍길동"},"created":true}"""
        val session = api(HttpStatusCode.OK, body).loginWithGoogle("google-id-token")
        assertEquals("ncs_x", session.token)
        assertEquals(Instant.parse("2026-12-28T09:00:00.123456Z"), session.expiresAt)
        assertEquals("홍길동", session.displayName)
        val sent = (requests.single().body as OutgoingContent.ByteArrayContent).bytes().decodeToString()
        assertEquals("""{"id_token":"google-id-token"}""", sent)
    }

    @Test
    fun logout_sends_given_token() = runTest {
        api(HttpStatusCode.NoContent, "").logout("ncs_old")
        assertEquals("Bearer ncs_old", requests.single().headers[HttpHeaders.Authorization])
    }

    @Test
    fun restore_login_sends_restore_flag() = runTest {
        val body = """{"access_token":"ncs_x","expires_at":"2026-12-28T09:00:00Z","user":{"id":"u1"},"created":false}"""
        api(HttpStatusCode.OK, body).loginWithGoogle("google-id-token", restore = true)
        val sent = (requests.single().body as OutgoingContent.ByteArrayContent).bytes().decodeToString()
        assertEquals("""{"id_token":"google-id-token","restore":true}""", sent)
    }

    @Test
    fun login_403_carries_delete_after() = runTest {
        val err = """{"error":{"code":"account_deletion_pending","message":"삭제를 요청한 계정입니다",
            "fields":[],"delete_after":"2026-12-28T09:00:00.5Z"}}"""
        try {
            api(HttpStatusCode.Forbidden, err).loginWithGoogle("t")
            fail("오류가 나지 않음")
        } catch (e: AuthError.DeletionPending) {
            assertEquals(Instant.parse("2026-12-28T09:00:00.5Z"), e.deleteAfter)
        }
    }

    @Test
    fun delete_account_reads_delete_after_and_tolerates_unreadable_body() = runTest {
        val at = api(HttpStatusCode.OK, """{"delete_after":"2026-12-28T09:00:00Z"}""").deleteAccount("ncs_me")
        assertEquals(Instant.parse("2026-12-28T09:00:00Z"), at)
        // 요청은 받아들여졌으므로 응답을 못 읽어도 실패가 아니다
        requests.clear()
        assertEquals(null, api(HttpStatusCode.OK, "oops").deleteAccount("ncs_me"))
    }

    @Test
    fun delete_account_sends_delete_me_with_token() = runTest {
        api(HttpStatusCode.OK, """{"delete_after":"2026-12-28T09:00:00Z"}""").deleteAccount("ncs_me")
        val request = requests.single()
        assertEquals("DELETE", request.method.value)
        assertEquals("/me", request.url.encodedPath)
        assertEquals("Bearer ncs_me", request.headers[HttpHeaders.Authorization])
    }

    @Test
    fun errors_map_to_auth_errors() = runTest {
        val err = """{"error":{"code":"invalid_credential","message":"구글 로그인 정보를 확인하지 못했습니다"}}"""
        assertLoginFails<AuthError.Rejected>(api(HttpStatusCode.Unauthorized, err))
        assertLoginFails<AuthError.DeletionPending>(api(HttpStatusCode.Forbidden, err))
        assertLoginFails<AuthError.Unavailable>(api(HttpStatusCode.ServiceUnavailable, err))
        assertLoginFails<AuthError.Failed>(api(HttpStatusCode.InternalServerError, "oops"))
    }

    @Test
    fun blank_base_url_is_unavailable() = runTest {
        val api = ApiAuthApi(createApiClient("", { null }, {}, MockEngine { error("보내면 안 됨") }), "")
        try {
            api.issueNonce()
            fail("오류가 나지 않음")
        } catch (e: AuthError.Unavailable) {
            assertTrue(requests.isEmpty())
        }
    }

    private suspend inline fun <reified E : AuthError> assertLoginFails(api: ApiAuthApi) {
        try {
            api.loginWithGoogle("t")
            fail("오류가 나지 않음")
        } catch (e: AuthError) {
            assertTrue("다른 오류: $e", e is E)
        }
    }
}
