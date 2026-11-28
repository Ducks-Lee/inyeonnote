package dev.namecard.app.accounts.domain

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.security.MessageDigest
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
    /** 삭제를 요청한 계정이다. deleteAfter가 지나면 완전히 지워지고, 그 전에는 되살릴 수 있다(모르면 null). */
    class DeletionPending(message: String, val deleteAfter: Instant? = null) : AuthError(message)
    /** 서버나 앱에 로그인 설정이 없거나, 서버가 지금 로그인을 받지 못한다. */
    class Unavailable(message: String) : AuthError(message)
    class Network(cause: Throwable) : AuthError("서버에 연결하지 못했습니다", cause)
    class Failed(message: String, cause: Throwable? = null) : AuthError(message, cause)
}

/** 서버의 계정 주소. 구현은 data 계층. */
interface AuthApi {
    /** 구글 로그인 한 번에 쓸 일회용 번호. */
    suspend fun issueNonce(): String
    /** restore: 삭제를 요청한 계정이면 되살려 로그인한다. false면 그런 계정은 AuthError.DeletionPending. */
    suspend fun loginWithGoogle(idToken: String, restore: Boolean = false): Session
    /** 서버에서 이 토큰을 폐기한다. */
    suspend fun logout(token: String)
    /**
     * 계정 삭제를 요청한다. 서버는 바로 지우지 않고 돌려준 시각(유예 기간 30일 뒤)에 지운다.
     * 그 전에 같은 구글 계정으로 다시 로그인하면 되살릴 수 있다. 시각을 읽지 못하면 null. 실패하면 AuthError를 던진다.
     */
    suspend fun deleteAccount(token: String): Instant?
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
        signedOutIf(token)
    }

    /** 지금 쓰는 토큰이 token일 때만 로그아웃하고 true. 그사이 다른 계정으로 로그인했으면 그대로 두고 false. */
    @Synchronized
    fun signedOutIf(token: String): Boolean {
        if (_session.value?.token != token) return false
        signedOut()
        return true
    }
}

/**
 * 로그인 순서: 일회용 번호 받기 → 구글 확인증 받기 → 서버 로그인 → 보관.
 * restore: 삭제를 요청한 계정을 되살린다. 되살리기도 구글 계정 선택과 서버 검증을 똑같이 거친다.
 */
suspend fun signInWithGoogle(
    api: AuthApi,
    google: GoogleIdTokenSource,
    holder: SessionHolder,
    restore: Boolean = false,
): Session {
    val nonce = api.issueNonce()
    val idToken = google.idToken(nonce)
    val session = api.loginWithGoogle(idToken, restore)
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

/**
 * 계정 삭제 진행 표시를 폰에 두는 곳. 구현은 data 계층.
 * 값은 삭제를 요청한 로그인 토큰의 지문(SHA-256)이다. 토큰 원문은 두지 않는다.
 */
interface DeletionMarkStore {
    fun load(): String?
    fun save(mark: String)
    fun clear()
}

/** 토큰의 지문. 어느 로그인의 삭제 표시인지 가리는 데만 쓴다. */
fun deletionMark(token: String): String =
    MessageDigest.getInstance("SHA-256").digest(token.toByteArray()).joinToString("") { "%02x".format(it) }

/**
 * 계정 삭제 요청. 서버는 유예 기간(30일) 뒤에 지우고, 지울 시각을 돌려준다(읽지 못하면 null).
 * 요청이 받아들여지면 서버가 모든 로그인을 끊으므로 폰도 로그아웃한다. 폰 기록 정리는 [LocalDataCleanup]이 맡는다.
 *
 * 1. 요청 전에 "삭제 진행 중" 표시를 폰에 둔다. 서버는 지웠는데 응답을 못 받은 채 앱이 꺼지거나, 다른 요청이 401을
 *    먼저 받아 로그아웃돼도 표시가 남아 있어서 폰 기록을 지울 수 있다.
 * 2. 성공하면 보낸 토큰이 지금 토큰일 때만 로그아웃한다. 응답이 늦게 와서 그사이 다른 계정으로 로그인했으면
 *    그 계정은 건드리지 않는다.
 * 3. 401(이미 지워졌거나 서버에서 로그인이 끝남)도 2와 같다. AuthError.Rejected를 던진다.
 * 4. 지워졌는지 모르는 실패(연결 끊김, 응답을 못 읽음, 서버 오류)는 표시를 남기고 던진다.
 *    지우지 않았다고 확실한 실패(삭제 대기 계정 등)는 표시를 지우고 던진다.
 */
suspend fun deleteAccount(api: AuthApi, holder: SessionHolder, marks: DeletionMarkStore): Instant? {
    val token = holder.currentToken() ?: throw AuthError.Rejected("로그인이 끝났습니다. 다시 로그인한 뒤 시도해 주세요")
    marks.save(deletionMark(token))
    val deleteAfter = try {
        api.deleteAccount(token)
    } catch (e: AuthError.Rejected) {
        if (!holder.signedOutIf(token)) marks.clear()
        throw e
    } catch (e: AuthError.Network) {
        throw e
    } catch (e: AuthError.Failed) {
        throw e
    } catch (e: AuthError) {
        marks.clear()
        throw e
    }
    if (!holder.signedOutIf(token)) marks.clear()
    return deleteAfter
}

/**
 * 삭제 진행 표시가 있는 상태에서 로그아웃되면(삭제 성공, 401, 기한 만료 모두) 폰 안의 기록을 지우고 표시를 지운다.
 * 앱을 켤 때 이미 로그아웃 상태인데 표시가 남아 있어도(지운 뒤 앱이 꺼짐) 지운다. 앱이 켜져 있는 동안 계속 지켜본다.
 * 표시를 남긴 로그인과 다른 로그인이 보이면(표시를 남긴 로그인의 로그아웃을 놓침) 그때도 지운다.
 */
class LocalDataCleanup(
    private val holder: SessionHolder,
    private val marks: DeletionMarkStore,
    private val clearLocalData: suspend () -> Unit,
) {
    suspend fun watch() {
        holder.session.collect { session ->
            val mark = marks.load() ?: return@collect
            if (session == null || deletionMark(session.token) != mark) {
                clearQuietly(clearLocalData)
                marks.clear()
            }
        }
    }
}

private suspend fun clearQuietly(clearLocalData: suspend () -> Unit) {
    try {
        clearLocalData()
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        // 폰 안의 기록(임시 파일)은 다음에 앱을 지우면 함께 지워진다
    }
}
