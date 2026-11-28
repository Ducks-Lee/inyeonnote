package dev.namecard.app.shared

import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.request.HttpRequestData
import io.ktor.client.request.get
import io.ktor.client.request.header
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpStatusCode
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ApiClientTest {
    private val requests = mutableListOf<HttpRequestData>()
    private val unauthorized = mutableListOf<String>()

    private fun client(status: HttpStatusCode, token: () -> String?) = createApiClient(
        "http://localhost:8000",
        tokenProvider = token,
        onUnauthorized = { unauthorized += it },
        engine = MockEngine { request ->
            requests += request
            respond("{}", status)
        },
    )

    @Test
    fun token_is_read_on_every_request() = runTest {
        var token: String? = "ncs_first"
        val client = client(HttpStatusCode.OK) { token }
        client.get("cards")
        token = "ncs_second"
        client.get("cards")
        assertEquals(listOf("Bearer ncs_first", "Bearer ncs_second"), requests.map { it.headers[HttpHeaders.Authorization] })
    }

    @Test
    fun no_header_without_token_and_no_test_user_header() = runTest {
        client(HttpStatusCode.OK) { null }.get("cards")
        assertNull(requests.single().headers[HttpHeaders.Authorization])
        assertNull(requests.single().headers["X-Dev-User"]) // 예전 시험 사용자 헤더는 앱에서 없앴다
    }

    @Test
    fun explicit_header_is_kept() = runTest {
        client(HttpStatusCode.OK) { "ncs_current" }.get("auth/logout") { header(HttpHeaders.Authorization, "Bearer ncs_old") }
        assertEquals("Bearer ncs_old", requests.single().headers[HttpHeaders.Authorization])
    }

    @Test
    fun unauthorized_with_token_signals_logout() = runTest {
        client(HttpStatusCode.Unauthorized) { "ncs_expired" }.get("cards")
        assertEquals(listOf("ncs_expired"), unauthorized)
    }

    @Test
    fun unauthorized_without_token_does_not_signal() = runTest {
        client(HttpStatusCode.Unauthorized) { null }.get("auth/google")
        assertEquals(emptyList<String>(), unauthorized)
    }
}
