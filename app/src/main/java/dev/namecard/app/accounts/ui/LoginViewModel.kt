package dev.namecard.app.accounts.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.accounts.domain.AuthApi
import dev.namecard.app.accounts.domain.AuthError
import dev.namecard.app.accounts.domain.GoogleIdTokenSource
import dev.namecard.app.accounts.domain.SessionHolder
import dev.namecard.app.accounts.domain.signInWithGoogle
import dev.namecard.app.accounts.domain.signOut
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch

// 표현 계층: 로그인 화면과 계정 화면의 상태.

data class LoginState(val busy: Boolean = false, val error: String? = null)

class LoginViewModel(private val api: AuthApi, private val holder: SessionHolder) : ViewModel() {
    private val _state = MutableStateFlow(LoginState())
    val state: StateFlow<LoginState> = _state.asStateFlow()

    fun signIn(google: GoogleIdTokenSource) {
        if (_state.value.busy) return // 두 번 눌러도 한 번만
        _state.value = LoginState(busy = true)
        viewModelScope.launch {
            try {
                signInWithGoogle(api, google, holder)
                _state.value = LoginState()
            } catch (e: AuthError.Cancelled) {
                _state.value = LoginState()
            } catch (e: AuthError) {
                _state.value = LoginState(error = e.message)
            }
        }
    }

    fun dismissError() = _state.update { it.copy(error = null) }
}

/**
 * appScope: 앱 전체가 살아 있는 동안의 작업 범위. 로그아웃 뒤 서버 토큰 폐기와 구글 로그인 상태 지우기는
 * 화면이 닫혀도 끝까지 하도록 이 범위에서 돌린다.
 */
class AccountViewModel(
    private val api: AuthApi,
    private val holder: SessionHolder,
    private val clearGoogleState: suspend () -> Unit,
    private val appScope: CoroutineScope,
) : ViewModel() {
    val session = holder.session
    private val _busy = MutableStateFlow(false)
    val busy: StateFlow<Boolean> = _busy.asStateFlow()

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
