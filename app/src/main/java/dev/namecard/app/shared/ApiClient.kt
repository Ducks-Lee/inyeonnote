package dev.namecard.app.shared

import io.ktor.client.HttpClient
import io.ktor.client.engine.HttpClientEngine
import io.ktor.client.engine.okhttp.OkHttp
import io.ktor.client.plugins.api.createClientPlugin
import io.ktor.client.plugins.contentnegotiation.ContentNegotiation
import io.ktor.client.plugins.defaultRequest
import io.ktor.client.request.header
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpStatusCode
import io.ktor.serialization.kotlinx.json.json
import kotlinx.serialization.json.Json

// 공통 인프라: 모든 기능(명함, 계정 등)이 함께 쓰는 서버 통신 클라이언트.
// 로그인 토큰을 요청마다 붙이고, 서버가 401(로그인 필요)로 답하면 알린다.

internal val apiJson = Json { ignoreUnknownKeys = true }

/**
 * 서버 통신에 쓰는 HTTP 클라이언트.
 * tokenProvider: 요청을 보낼 때마다 불러 지금 쓸 서버 로그인 토큰을 받는다. null이면 헤더를 붙이지 않는다.
 * onUnauthorized: 토큰을 붙인 요청에 서버가 401로 답하면 그 요청에 실었던 토큰을 넘겨 부른다(토큰 만료·로그아웃·폐기).
 *   받는 쪽은 그 토큰이 지금 토큰과 같을 때만 로그아웃한다. 다시 로그인한 뒤 늦게 도착한 옛 토큰의 401이 새 로그인을 지우지 않게 하기 위해서다.
 */
fun createApiClient(
    baseUrl: String,
    tokenProvider: () -> String?,
    onUnauthorized: (sentToken: String) -> Unit,
    engine: HttpClientEngine = OkHttp.create(),
): HttpClient = HttpClient(engine) {
    install(ContentNegotiation) { json(apiJson) }
    defaultRequest {
        url(baseUrl.trimEnd('/') + "/")
    }
    install(
        createClientPlugin("SessionToken") {
            onRequest { request, _ ->
                if (request.headers[HttpHeaders.Authorization] == null) {
                    tokenProvider()?.let { request.header(HttpHeaders.Authorization, "Bearer $it") }
                }
            }
            onResponse { response ->
                val sentToken = response.call.request.headers[HttpHeaders.Authorization]?.removePrefix("Bearer ")
                if (response.status == HttpStatusCode.Unauthorized && sentToken != null) onUnauthorized(sentToken)
            }
        },
    )
}
