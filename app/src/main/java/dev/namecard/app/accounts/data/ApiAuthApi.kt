package dev.namecard.app.accounts.data

import dev.namecard.app.accounts.domain.AuthApi
import dev.namecard.app.accounts.domain.AuthError
import dev.namecard.app.accounts.domain.Session
import io.ktor.client.HttpClient
import io.ktor.client.call.body
import io.ktor.client.request.delete
import io.ktor.client.request.header
import io.ktor.client.request.post
import io.ktor.client.request.setBody
import io.ktor.client.statement.HttpResponse
import io.ktor.http.ContentType
import io.ktor.http.HttpHeaders
import io.ktor.http.contentType
import io.ktor.http.isSuccess
import kotlinx.coroutines.CancellationException
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import java.time.Instant
import java.time.OffsetDateTime

// 데이터 계층: 서버의 계정 주소(/auth/nonce, /auth/google, /auth/logout, 계정 삭제 DELETE /me).

@Serializable
internal data class NonceDto(val nonce: String)

@Serializable
internal data class GoogleLoginInDto(
    @SerialName("id_token") val idToken: String,
    // 기본값(false)은 보내지 않는다. 되살리기일 때만 "restore": true가 실린다
    val restore: Boolean = false,
) {
    override fun toString(): String = "GoogleLoginInDto(idToken=***)"
}

@Serializable
internal data class UserDto(val id: String, @SerialName("display_name") val displayName: String = "")

@Serializable
internal data class LoginDto(
    @SerialName("access_token") val accessToken: String,
    @SerialName("expires_at") val expiresAt: String,
    val user: UserDto,
) {
    override fun toString(): String = "LoginDto(expiresAt=$expiresAt, user=$user)"
}

@Serializable
internal data class DeletionDto(@SerialName("delete_after") val deleteAfter: String)

@Serializable
private data class AuthErrorDto(val error: AuthErrorBodyDto)

@Serializable
private data class AuthErrorBodyDto(
    val code: String,
    val message: String,
    // 삭제를 요청한 계정으로 로그인했을 때(403) 서버가 지울 시각을 함께 준다
    @SerialName("delete_after") val deleteAfter: String? = null,
)

class ApiAuthApi(private val client: HttpClient, private val baseUrl: String) : AuthApi {

    override suspend fun issueNonce(): String = send { client.post("auth/nonce") }.read<NonceDto>().nonce

    override suspend fun loginWithGoogle(idToken: String, restore: Boolean): Session {
        val dto = send {
            client.post("auth/google") {
                contentType(ContentType.Application.Json)
                setBody(GoogleLoginInDto(idToken, restore))
            }
        }.read<LoginDto>()
        val expiresAt = try {
            OffsetDateTime.parse(dto.expiresAt).toInstant()
        } catch (e: Exception) {
            throw AuthError.Failed("서버 응답을 읽지 못했습니다", e)
        }
        return Session(dto.accessToken, expiresAt, dto.user.displayName)
    }

    override suspend fun logout(token: String) {
        send { client.post("auth/logout") { header(HttpHeaders.Authorization, "Bearer $token") } }
    }

    override suspend fun deleteAccount(token: String): Instant? {
        val response = send { client.delete("me") { header(HttpHeaders.Authorization, "Bearer $token") } }
        // 요청은 이미 받아들여졌다. 지울 시각을 못 읽어도 실패로 보지 않는다
        return try {
            parseInstant(response.body<DeletionDto>().deleteAfter)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            null
        }
    }

    private fun parseInstant(text: String?): Instant? =
        text?.let { runCatching { OffsetDateTime.parse(it).toInstant() }.getOrNull() }

    /** 요청을 보내고, 실패는 모두 AuthError로 바꾼다. 코루틴 취소는 그대로 넘긴다. */
    private suspend fun send(request: suspend () -> HttpResponse): HttpResponse {
        if (baseUrl.isBlank()) throw AuthError.Unavailable("서버 주소가 설정되지 않았습니다")
        val response = try {
            request()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            throw AuthError.Network(e)
        }
        if (!response.status.isSuccess()) throw errorOf(response)
        return response
    }

    private suspend inline fun <reified T> HttpResponse.read(): T = try {
        body<T>()
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        throw AuthError.Failed("서버 응답을 읽지 못했습니다", e)
    }

    private suspend fun errorOf(response: HttpResponse): AuthError {
        val status = response.status.value
        val body = try {
            response.body<AuthErrorDto>().error
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            null
        }
        val message = body?.message ?: "서버 오류($status)"
        return when (status) {
            401 -> AuthError.Rejected(message)
            403 -> AuthError.DeletionPending(message, parseInstant(body?.deleteAfter))
            503 -> AuthError.Unavailable(message)
            else -> AuthError.Failed(message)
        }
    }
}
