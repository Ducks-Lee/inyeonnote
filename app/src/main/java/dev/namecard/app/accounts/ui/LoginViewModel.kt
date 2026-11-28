package dev.namecard.app.accounts.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.accounts.domain.AuthApi
import dev.namecard.app.accounts.domain.AuthError
import dev.namecard.app.accounts.domain.DeletionMarkStore
import dev.namecard.app.accounts.domain.GoogleIdTokenSource
import dev.namecard.app.accounts.domain.SessionHolder
import dev.namecard.app.accounts.domain.deleteAccount
import dev.namecard.app.accounts.domain.signInWithGoogle
import dev.namecard.app.accounts.domain.signOut
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import java.time.Instant

// 표현 계층: 로그인 화면과 계정 화면의 상태.

/** restoreDeleteAfter: 삭제를 요청한 계정으로 로그인했을 때 그 계정이 지워질 시각. 되살릴지 묻는 창을 띄운다. */
data class LoginState(val busy: Boolean = false, val error: String? = null, val restoreDeleteAfter: Instant? = null)

class LoginViewModel(private val api: AuthApi, private val holder: SessionHolder) : ViewModel() {
    private val _state = MutableStateFlow(LoginState())
    val state: StateFlow<LoginState> = _state.asStateFlow()

    /** restore: 삭제를 요청한 계정을 되살리며 로그인한다(되살릴지 묻는 창에서 [되살리기]를 고른 경우). */
    fun signIn(google: GoogleIdTokenSource, restore: Boolean = false) {
        if (_state.value.busy) return // 두 번 눌러도 한 번만
        _state.value = LoginState(busy = true)
        viewModelScope.launch {
            try {
                signInWithGoogle(api, google, holder, restore)
                _state.value = LoginState()
            } catch (e: AuthError.Cancelled) {
                _state.value = LoginState()
            } catch (e: AuthError.DeletionPending) {
                _state.value = if (e.deleteAfter != null) {
                    LoginState(restoreDeleteAfter = e.deleteAfter)
                } else {
                    LoginState(error = e.message)
                }
            } catch (e: AuthError) {
                _state.value = LoginState(error = e.message)
            }
        }
    }

    fun dismissError() = _state.update { it.copy(error = null) }

    /** 되살릴지 묻는 창에서 [취소]. 계정은 예정대로 지워진다. */
    fun dismissRestore() = _state.update { it.copy(restoreDeleteAfter = null) }
}

/** 계정 화면 상태. deleteError: 계정 삭제가 실패했을 때 보여 줄 문구. */
data class AccountState(val deleting: Boolean = false, val deleteError: String? = null)

/**
 * appScope: 앱 전체가 살아 있는 동안의 작업 범위. 로그아웃 뒤 서버 토큰 폐기와 구글 로그인 상태 지우기,
 * 계정 삭제는 화면이 닫혀도 끝까지 하도록 이 범위에서 돌린다.
 * 계정을 지운 뒤 폰 기록 정리는 앱 전체에서 도는 LocalDataCleanup이 삭제 진행 표시(deletionMarks)를 보고 한다.
 */
class AccountViewModel(
    private val api: AuthApi,
    private val holder: SessionHolder,
    private val clearGoogleState: suspend () -> Unit,
    private val appScope: CoroutineScope,
    private val deletionMarks: DeletionMarkStore,
) : ViewModel() {
    val session = holder.session
    private val _busy = MutableStateFlow(false)
    val busy: StateFlow<Boolean> = _busy.asStateFlow()
    private val _state = MutableStateFlow(AccountState())
    val state: StateFlow<AccountState> = _state.asStateFlow()

    /** 계정 삭제. 성공하면 로그아웃 상태가 되어 화면이 로그인 화면으로 바뀐다. 실패하면 문구를 보여 준다. */
    fun deleteAccount() {
        if (_busy.value) return // 두 번 눌러도 한 번만. 로그아웃 중에도 받지 않는다
        _busy.value = true
        _state.value = AccountState(deleting = true)
        appScope.launch {
            try {
                deleteAccount(api, holder, deletionMarks)
                _state.value = AccountState()
            } catch (e: AuthError.Rejected) {
                // 401: 앞 요청으로 이미 지워졌거나 서버에서 로그인이 끝났다. 로그아웃되어 로그인 화면으로 가므로 오류로 보이지 않는다
                _state.value = AccountState()
            } catch (e: AuthError) {
                _state.value = AccountState(deleteError = "계정을 지우지 못했습니다. ${e.message}")
            } finally {
                _busy.value = false
            }
        }
    }

    fun dismissDeleteError() = _state.update { it.copy(deleteError = null) }

    fun logout() {
        if (_busy.value) return
        _busy.value = true
        appScope.launch {
            try {
                signOut(api, holder)
                clearGoogleState()
            } finally {
                _busy.value = false
            }
        }
    }
}
