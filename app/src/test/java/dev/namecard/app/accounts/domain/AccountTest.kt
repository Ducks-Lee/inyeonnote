package dev.namecard.app.accounts.domain

import kotlinx.coroutines.launch
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.UnconfinedTestDispatcher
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

private val DELETE_AFTER: Instant = NOW.plusSeconds(30L * 24 * 3600)

private class FakeApi(var failLogout: Boolean = false, var deleteError: AuthError? = null) : AuthApi {
    val calls = mutableListOf<String>()
    override suspend fun issueNonce(): String = "nonce-1".also { calls += "nonce" }
    override suspend fun loginWithGoogle(idToken: String, restore: Boolean): Session {
        calls += if (restore) "restore:$idToken" else "login:$idToken"
        return Session("ncs_new", NOW.plusSeconds(3600), "홍길동")
    }
    override suspend fun logout(token: String) {
        calls += "logout:$token"
        if (failLogout) throw AuthError.Network(RuntimeException("꺼짐"))
    }
    override suspend fun deleteAccount(token: String): Instant? {
        calls += "delete:$token"
        deleteError?.let { throw it }
        return DELETE_AFTER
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
    fun restore_sign_in_asks_server_to_restore() = runTest {
        val holder = SessionHolder(MemoryStore(), clock)
        val api = FakeApi()
        signInWithGoogle(api, { nonce -> "id-token-for-$nonce" }, holder, restore = true)
        assertEquals(listOf("nonce", "restore:id-token-for-nonce-1"), api.calls)
        assertEquals("ncs_new", holder.currentToken())
    }

    @Test
    fun delete_request_returns_delete_after_and_signs_out() = runTest {
        val holder = me()
        val marks = MemoryMarks()
        assertEquals(DELETE_AFTER, deleteAccount(FakeApi(), holder, marks))
        assertNull(holder.currentToken())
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

    private class MemoryMarks(var mark: String? = null) : DeletionMarkStore {
        override fun load() = mark
        override fun save(mark: String) { this.mark = mark }
        override fun clear() { mark = null }
    }

    private fun me() = SessionHolder(MemoryStore(Session("ncs_me", NOW.plusSeconds(60), "")), clock)

    /** 앱 전체에서 도는 정리 감시를 시험 안에서 띄운다. 지운 횟수를 돌려준다. */
    private fun TestScope.watch(holder: SessionHolder, marks: DeletionMarkStore, fail: Boolean = false): () -> Int {
        var cleared = 0
        backgroundScope.launch(UnconfinedTestDispatcher(testScheduler)) {
            LocalDataCleanup(holder, marks) {
                cleared++
                if (fail) throw java.io.IOException("디스크")
            }.watch()
        }
        return { cleared }
    }

    @Test
    fun delete_account_signs_out_and_clears_phone_data_after_server_deletes() = runTest {
        val store = MemoryStore(Session("ncs_me", NOW.plusSeconds(60), ""))
        val holder = SessionHolder(store, clock)
        val api = FakeApi()
        val marks = MemoryMarks()
        val cleared = watch(holder, marks)
        deleteAccount(api, holder, marks)
        assertEquals(listOf("delete:ncs_me"), api.calls)
        assertNull(holder.session.value)
        assertNull(store.saved)
        assertEquals(1, cleared())
        assertNull(marks.mark)
    }

    @Test
    fun mark_is_saved_before_request_and_holds_only_token_fingerprint() = runTest {
        val holder = me()
        val marks = MemoryMarks()
        var seen: String? = null
        val api = object : AuthApi by FakeApi() {
            override suspend fun deleteAccount(token: String): Instant? {
                seen = marks.mark
                throw AuthError.Network(RuntimeException("꺼짐"))
            }
        }
        try { deleteAccount(api, holder, marks) } catch (e: AuthError.Network) {}
        assertEquals(deletionMark("ncs_me"), seen)
        assertFalse(seen!!.contains("ncs_me"))
    }

    @Test
    fun failed_delete_keeps_login_phone_data_and_mark_so_user_can_retry() = runTest {
        for (error in listOf(AuthError.Network(RuntimeException("꺼짐")), AuthError.Failed("서버 오류가 났습니다"))) {
            val holder = me()
            val marks = MemoryMarks()
            val cleared = watch(holder, marks)
            try {
                deleteAccount(FakeApi(deleteError = error), holder, marks)
                fail("실패가 전달되지 않음")
            } catch (e: AuthError) {
                assertEquals("ncs_me", holder.currentToken())
                assertEquals(0, cleared())
                assertEquals(deletionMark("ncs_me"), marks.mark) // 지워졌는지 모르므로 남긴다
            }
        }
    }

    @Test
    fun refusal_that_surely_did_not_delete_drops_mark() = runTest {
        val holder = me()
        val marks = MemoryMarks()
        try {
            deleteAccount(FakeApi(deleteError = AuthError.DeletionPending("삭제 대기 중")), holder, marks)
            fail("실패가 전달되지 않음")
        } catch (e: AuthError.DeletionPending) {
            assertEquals("ncs_me", holder.currentToken())
            assertNull(marks.mark)
        }
    }

    @Test
    fun delete_rejected_because_already_deleted_signs_out_and_clears() = runTest {
        val holder = me()
        val marks = MemoryMarks()
        val cleared = watch(holder, marks)
        try {
            deleteAccount(FakeApi(deleteError = AuthError.Rejected("로그인이 필요합니다")), holder, marks)
            fail("401이 전달되지 않음")
        } catch (e: AuthError.Rejected) {
            assertNull(holder.currentToken())
            assertEquals(1, cleared())
            assertNull(marks.mark)
        }
    }

    @Test
    fun late_delete_response_does_not_touch_newer_login() = runTest {
        for (error in listOf(null, AuthError.Rejected("로그인이 필요합니다"))) {
            val holder = me()
            val marks = MemoryMarks()
            val cleared = watch(holder, marks)
            val api = object : AuthApi by FakeApi() {
                override suspend fun deleteAccount(token: String): Instant? {
                    // 응답을 기다리는 사이 로그아웃하고 다른 계정으로 로그인했다
                    holder.signedOut()
                    holder.signedIn(Session("ncs_other", NOW.plusSeconds(60), "다른 사람"))
                    error?.let { throw it }
                    return DELETE_AFTER
                }
            }
            try { deleteAccount(api, holder, marks) } catch (e: AuthError.Rejected) {}
            assertEquals("ncs_other", holder.currentToken())
            assertNull(marks.mark)
            assertEquals(1, cleared()) // 앞 계정이 로그아웃될 때 한 번만 지웠다
        }
    }

    @Test
    fun other_request_401_after_lost_delete_response_still_clears_phone_data() = runTest {
        val holder = me()
        val marks = MemoryMarks()
        val cleared = watch(holder, marks)
        try {
            deleteAccount(FakeApi(deleteError = AuthError.Network(RuntimeException("응답 끊김"))), holder, marks)
        } catch (e: AuthError.Network) {}
        assertEquals(0, cleared())
        holder.rejected("ncs_me") // 다른 서버 요청이 401을 받아 공용 연결이 로그아웃시킴
        assertEquals(1, cleared())
        assertNull(marks.mark)
    }

    @Test
    fun app_start_signed_out_with_leftover_mark_clears_phone_data() = runTest {
        val holder = SessionHolder(MemoryStore(null), clock)
        val marks = MemoryMarks(deletionMark("ncs_me"))
        val cleared = watch(holder, marks)
        assertEquals(1, cleared())
        assertNull(marks.mark)
    }

    @Test
    fun app_start_with_another_login_and_leftover_mark_clears_phone_data() = runTest {
        val holder = SessionHolder(MemoryStore(Session("ncs_other", NOW.plusSeconds(60), "")), clock)
        val marks = MemoryMarks(deletionMark("ncs_me"))
        val cleared = watch(holder, marks)
        assertEquals(1, cleared())
        assertNull(marks.mark)
    }

    @Test
    fun ordinary_logout_without_mark_keeps_phone_data() = runTest {
        val holder = me()
        val marks = MemoryMarks()
        val cleared = watch(holder, marks)
        holder.signedOut()
        assertEquals(0, cleared())
    }

    @Test
    fun failure_while_clearing_phone_data_does_not_fail_deletion() = runTest {
        val holder = me()
        val marks = MemoryMarks()
        val cleared = watch(holder, marks, fail = true)
        deleteAccount(FakeApi(), holder, marks)
        assertNull(holder.currentToken())
        assertEquals(1, cleared())
        assertNull(marks.mark)
    }

    @Test
    fun session_text_hides_token() {
        assertFalse(Session("ncs_secret", NOW, "홍길동").toString().contains("ncs_secret"))
    }
}
