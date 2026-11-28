package dev.namecard.app.accounts.ui

import dev.namecard.app.accounts.domain.AuthApi
import dev.namecard.app.accounts.domain.AuthError
import dev.namecard.app.accounts.domain.DeletionMarkStore
import dev.namecard.app.accounts.domain.Session
import dev.namecard.app.accounts.domain.SessionHolder
import dev.namecard.app.accounts.domain.SessionStore
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.time.Clock
import java.time.Instant
import java.time.ZoneOffset

private val NOW: Instant = Instant.parse("2026-11-28T09:00:00Z")

private class Store(var saved: Session?) : SessionStore {
    override fun load() = saved
    override fun save(session: Session) { saved = session }
    override fun clear() { saved = null }
}

private class Api(val deleteError: AuthError? = null) : AuthApi {
    var deletes = 0
    override suspend fun issueNonce() = "n"
    override suspend fun loginWithGoogle(idToken: String, restore: Boolean) = Session("t", NOW, "")
    override suspend fun logout(token: String) {}
    override suspend fun deleteAccount(token: String): java.time.Instant? {
        deletes++
        deleteError?.let { throw it }
        return NOW
    }
}

private class Marks : DeletionMarkStore {
    var mark: String? = null
    override fun load() = mark
    override fun save(mark: String) { this.mark = mark }
    override fun clear() { mark = null }
}

@OptIn(ExperimentalCoroutinesApi::class)
class AccountViewModelTest {
    private val dispatcher = UnconfinedTestDispatcher()
    private val holder = SessionHolder(Store(Session("ncs_me", NOW.plusSeconds(60), "")), Clock.fixed(NOW, ZoneOffset.UTC))

    @Before fun setUp() = Dispatchers.setMain(dispatcher)

    @After fun tearDown() = Dispatchers.resetMain()

    private val marks = Marks()

    private fun vm(api: Api, cleared: MutableList<String>) =
        AccountViewModel(api, holder, { cleared += "google" }, CoroutineScope(dispatcher), marks)

    @Test
    fun delete_success_signs_out_without_error() {
        val cleared = mutableListOf<String>()
        val model = vm(Api(), cleared)
        model.deleteAccount()
        assertNull(holder.session.value)
        assertTrue(cleared.isEmpty()) // 폰 기록은 앱 전체의 정리 감시가 지운다
        assertFalse(model.state.value.deleting)
        assertNull(model.state.value.deleteError)
    }

    @Test
    fun delete_401_is_not_shown_as_failure() {
        val model = vm(Api(AuthError.Rejected("로그인이 필요합니다")), mutableListOf())
        model.deleteAccount()
        assertNull(holder.session.value)
        assertNull(model.state.value.deleteError)
        assertFalse(model.busy.value)
    }

    @Test
    fun delete_failure_shows_message_and_keeps_login() {
        val cleared = mutableListOf<String>()
        val model = vm(Api(AuthError.Network(RuntimeException("꺼짐"))), cleared)
        model.deleteAccount()
        assertEquals("ncs_me", holder.currentToken())
        assertTrue(model.state.value.deleteError!!.contains("서버에 연결하지 못했습니다"))
        assertTrue(cleared.isEmpty())
        model.dismissDeleteError()
        assertNull(model.state.value.deleteError)
        assertFalse(model.busy.value)
    }
}
