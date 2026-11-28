package dev.namecard.app.accounts.domain

import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.fail
import org.junit.Test
import java.time.Clock
import java.time.Instant
import java.time.ZoneOffset

private val NOW: Instant = Instant.parse("2026-11-28T09:00:00Z")
private val clock: Clock = Clock.fixed(NOW, ZoneOffset.UTC)

private class MemoryStore(var saved: Session? = null) : SessionStore {
    override fun load() = saved
    override fun save(session: Session) { saved = session }
    override fun clear() { saved = null }
}

private class FakeApi(var failLogout: Boolean = false) : AuthApi {
    val calls = mutableListOf<String>()
    override suspend fun issueNonce(): String = "nonce-1".also { calls += "nonce" }
    override suspend fun loginWithGoogle(idToken: String): Session {
        calls += "login:$idToken"
        return Session("ncs_new", NOW.plusSeconds(3600), "홍길동")
    }
    override suspend fun logout(token: String) {
        calls += "logout:$token"
        if (failLogout) throw AuthError.Network(RuntimeException("꺼짐"))
    }
}

class AccountTest {
    @Test
    fun sign_in_passes_server_nonce_to_google_and_saves_session() = runTest {
        val store = MemoryStore()
        val holder = SessionHolder(store, clock)
        val api = FakeApi()
        signInWithGoogle(api, { nonce -> "id-token-for-$nonce" }, holder)
        assertEquals(listOf("nonce", "login:id-token-for-nonce-1"), api.calls)
        assertEquals("ncs_new", holder.currentToken())
        assertEquals("ncs_new", store.saved?.token)
    }

    @Test
    fun cancelled_google_sign_in_saves_nothing() = runTest {
        val holder = SessionHolder(MemoryStore(), clock)
        try {
            signInWithGoogle(FakeApi(), { throw AuthError.Cancelled() }, holder)
            fail("취소가 전달되지 않음")
        } catch (e: AuthError.Cancelled) {
            assertNull(holder.session.value)
        }
    }

    @Test
    fun expired_saved_session_is_not_used() {
        val holder = SessionHolder(MemoryStore(Session("ncs_old", NOW, "")), clock)
        assertNull(holder.session.value)
        assertNull(holder.currentToken())
    }

    @Test
    fun sign_out_clears_phone_copy_even_if_server_fails() = runTest {
        val store = MemoryStore(Session("ncs_old", NOW.plusSeconds(60), ""))
        val holder = SessionHolder(store, clock)
        val api = FakeApi(failLogout = true)
        signOut(api, holder)
        assertEquals(listOf("logout:ncs_old"), api.calls)
        assertNull(store.saved)
        assertNull(holder.currentToken())
    }

    @Test
    fun session_that_expires_while_app_is_open_signs_out() {
        val store = MemoryStore()
        var now = NOW
        val moving = object : Clock() {
            override fun instant(): Instant = now
            override fun getZone(): ZoneOffset = ZoneOffset.UTC
            override fun withZone(zone: java.time.ZoneId?): Clock = this
        }
        val holder = SessionHolder(store, moving)
        holder.signedIn(Session("ncs_new", NOW.plusSeconds(60), ""))
        assertEquals("ncs_new", holder.currentToken())
        now = NOW.plusSeconds(60)
        assertNull(holder.currentToken())
        assertNull(holder.session.value) // 화면이 로그인 화면으로 돌아간다
        assertNull(store.saved)
    }

    @Test
    fun failed_save_leaves_signed_out() = runTest {
        val failing = object : SessionStore {
            override fun load(): Session? = null
            override fun save(session: Session) = throw AuthError.Failed("저장 실패")
            override fun clear() {}
        }
        val holder = SessionHolder(failing, clock)
        try {
            signInWithGoogle(FakeApi(), { "id" }, holder)
            fail("저장 실패가 전달되지 않음")
        } catch (e: AuthError.Failed) {
            assertNull(holder.session.value)
        }
    }

    @Test
    fun late_rejection_of_old_token_keeps_new_login() {
        val holder = SessionHolder(MemoryStore(), clock)
        holder.signedIn(Session("ncs_new", NOW.plusSeconds(60), ""))
        holder.rejected("ncs_old")
        assertEquals("ncs_new", holder.currentToken())
        holder.rejected("ncs_new")
        assertNull(holder.currentToken())
    }

    @Test
    fun session_text_hides_token() {
        assertFalse(Session("ncs_secret", NOW, "홍길동").toString().contains("ncs_secret"))
    }
}
