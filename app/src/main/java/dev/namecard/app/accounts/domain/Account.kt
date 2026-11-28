package dev.namecard.app.accounts.domain

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.time.Clock
import java.time.Instant

// 도메인 계층: 로그인 상태와 규칙. 안드로이드나 HTTP를 모른다.
// 로그인 흐름: 서버에서 일회용 번호를 받는다 → 그 번호를 실어 구글 로그인 → 받은 구글 확인증을 서버에 보낸다
// → 서버 로그인 토큰을 받아 폰에 (키 저장소로 암호화해) 보관 → 이후 요청마다 그 토큰을 붙인다.

/** 서버가 내준 로그인. token은 서버 로그인 토큰 원문이라 출력되지 않게 toString에서 뺀다. */
class Session(val token: String, val expiresAt: Instant, val displayName: String) {
    fun isActive(now: Instant): Boolean = now.isBefore(expiresAt)
    override fun toString(): String = "Session(expiresAt=$expiresAt, displayName=$displayName)"
    override fun equals(other: Any?): Boolean =
        other is Session && other.token == token && other.expiresAt == expiresAt && other.displayName == displayName
    override fun hashCode(): Int = token.hashCode()
}

sealed class AuthError(message: String, cause: Throwable? = null) : Exception(message, cause) {
    /** 사용자가 구글 계정 선택 창을 닫았다. 오류로 보여 주지 않는다. */
    class Cancelled : AuthError("로그인을 취소했습니다")
    /** 기기에 구글 계정이 없거나 고를 수 있는 계정이 없다. */
    class NoGoogleAccount : AuthError("이 폰에서 쓸 수 있는 구글 계정이 없습니다. 설정에서 구글 계정을 추가해 주세요")
    /** 구글 확인증을 서버가 받지 않았다(위조, 만료, 일회용 번호 재사용 등). 다시 로그인하면 된다. */
    class Rejected(message: String) : AuthError(message)
    class DeletionPending(message: String) : AuthError(message)
    /** 서버나 앱에 로그인 설정이 없거나, 서버가 지금 로그인을 받지 못한다. */
    class Unavailable(message: String) : AuthError(message)
    class Network(cause: Throwable) : AuthError("서버에 연결하지 못했습니다", cause)
    class Failed(message: String, cause: Throwable? = null) : AuthError(message, cause)
}

/** 서버의 계정 주소. 구현은 data 계층. */
interface AuthApi {
    /** 구글 로그인 한 번에 쓸 일회용 번호. */
    suspend fun issueNonce(): String
    suspend fun loginWithGoogle(idToken: String): Session
    /** 서버에서 이 토큰을 폐기한다. */
    suspend fun logout(token: String)
}

/** 구글 계정 선택 창을 띄워, 주어진 일회용 번호가 실린 구글 확인증(ID 토큰)을 받는다. 구현은 data 계층. */
fun interface GoogleIdTokenSource {
    suspend fun idToken(nonce: String): String
}

/** 폰 안의 로그인 보관소. 구현은 data 계층(키 저장소로 암호화). */
interface SessionStore {
    fun load(): Session?
    /** 저장하지 못하면 AuthError.Failed를 던진다. 그때 로그인은 끝나지 않은 것으로 본다. */
    fun save(session: Session)
    fun clear()
}

/**
 * 지금 로그인 상태. 앱 전체에서 하나를 함께 쓴다.
 * 기한이 지난 토큰은 쓰지 않는다(서버에 보내도 401이라서). 서버가 401로 답하면 로그인을 지운다.
 */
class SessionHolder(private val store: SessionStore, private val clock: Clock = Clock.systemUTC()) {
    private val _session = MutableStateFlow(store.load()?.takeIf { it.isActive(clock.instant()) })
    val session: StateFlow<Session?> = _session.asStateFlow()

    /**
     * 요청에 붙일 토큰. 로그인하지 않았으면 null.
     * 앱이 켜져 있는 동안 기한이 지났으면 로그아웃 상태로 바꾸고 null을 준다(화면은 로그인 화면으로 돌아간다).
     */
    @Synchronized
    fun currentToken(): String? {
        val current = _session.value ?: return null
        if (current.isActive(clock.instant())) return current.token
        signedOut()
        return null
    }

    @Synchronized
    fun signedIn(session: Session) {
        store.save(session)
        _session.value = session
    }

    /** 로그아웃. 폰에 남은 토큰 사본을 지운다. */
    @Synchronized
    fun signedOut() {
        store.clear()
        _session.value = null
    }

    /** 서버가 이 토큰을 받지 않았다(401). 지금 쓰는 토큰일 때만 로그아웃한다. */
    @Synchronized
    fun rejected(token: String) {
        if (_session.value?.token == token) signedOut()
    }
}

/** 로그인 순서: 일회용 번호 받기 → 구글 확인증 받기 → 서버 로그인 → 보관. */
suspend fun signInWithGoogle(api: AuthApi, google: GoogleIdTokenSource, holder: SessionHolder): Session {
    val nonce = api.issueNonce()
    val idToken = google.idToken(nonce)
    val session = api.loginWithGoogle(idToken)
    holder.signedIn(session)
    return session
}

/** 로그아웃: 서버의 토큰 폐기는 시도만 하고(실패해도 폰의 사본은 지운다), 폰의 사본을 지운다. */
suspend fun signOut(api: AuthApi, holder: SessionHolder) {
    val token = holder.session.value?.token
    holder.signedOut()
    if (token != null) {
        try {
            api.logout(token)
        } catch (e: AuthError) {
            // 서버가 꺼져 있어도 로그아웃은 된다. 남은 토큰은 서버에서 기한이 지나면 쓸 수 없다
        }
    }
}
