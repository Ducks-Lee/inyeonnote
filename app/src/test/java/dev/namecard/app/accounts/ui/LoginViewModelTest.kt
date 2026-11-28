package dev.namecard.app.accounts.ui

import dev.namecard.app.accounts.domain.AuthApi
import dev.namecard.app.accounts.domain.AuthError
import dev.namecard.app.accounts.domain.Session
import dev.namecard.app.accounts.domain.SessionHolder
import dev.namecard.app.accounts.domain.SessionStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Test
import java.time.Clock
import java.time.Instant
import java.time.ZoneOffset

private val T: Instant = Instant.parse("2026-11-28T09:00:00Z")
private val DELETE_AFTER: Instant = Instant.parse("2026-12-28T09:00:00Z")

private class EmptyStore : SessionStore {
    var saved: Session? = null
    override fun load() = saved
    override fun save(session: Session) { saved = session }
    override fun clear() { saved = null }
}

/** 삭제를 요청한 계정 흉내: restore=false면 403, true면 로그인. */
private class PendingApi(val deleteAfter: Instant?) : AuthApi {
    val restores = mutableListOf<Boolean>()
    override suspend fun issueNonce() = "n"
    override suspend fun loginWithGoogle(idToken: String, restore: Boolean): Session {
        restores += restore
        if (!restore) throw AuthError.DeletionPending("삭제를 요청한 계정입니다", deleteAfter)
        return Session("ncs_back", T.plusSeconds(3600), "홍길동")
    }
    override suspend fun logout(token: String) {}
    override suspend fun deleteAccount(token: String): Instant? = null
}

@OptIn(ExperimentalCoroutinesApi::class)
class LoginViewModelTest {
    private val holder = SessionHolder(EmptyStore(), Clock.fixed(T, ZoneOffset.UTC))

    @Before fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())

    @After fun tearDown() = Dispatchers.resetMain()

    @Test
    fun pending_account_asks_to_restore_then_restore_signs_in() {
        val api = PendingApi(DELETE_AFTER)
        val model = LoginViewModel(api, holder)

        model.signIn({ "id" })
        assertEquals(DELETE_AFTER, model.state.value.restoreDeleteAfter)
        assertNull(model.state.value.error)
        assertNull(holder.currentToken())

        model.dismissRestore()
        model.signIn({ "id" }, restore = true)
        assertEquals(listOf(false, true), api.restores)
        assertEquals("ncs_back", holder.currentToken())
        assertNull(model.state.value.restoreDeleteAfter)
    }

    @Test
    fun cancel_keeps_signed_out() {
        val model = LoginViewModel(PendingApi(DELETE_AFTER), holder)
        model.signIn({ "id" })
        model.dismissRestore()
        assertNull(model.state.value.restoreDeleteAfter)
        assertNull(holder.currentToken())
    }

    @Test
    fun pending_without_date_shows_message() {
        val model = LoginViewModel(PendingApi(null), holder)
        model.signIn({ "id" })
        assertNull(model.state.value.restoreDeleteAfter)
        assertEquals("삭제를 요청한 계정입니다", model.state.value.error)
    }

    @Test
    fun date_is_shown_in_korean_time() {
        // 12월 28일 오후 6시(한국 시간) → "12월 28일". 한국 시간으로 날짜가 넘어가는 경우도 확인
        assertEquals("12월 28일", koreanDate(DELETE_AFTER))
        assertEquals("12월 29일", koreanDate(Instant.parse("2026-12-28T15:30:00Z")))
    }
}
