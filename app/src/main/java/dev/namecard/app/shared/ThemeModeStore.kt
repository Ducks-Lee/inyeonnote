package dev.namecard.app.shared

import android.content.Context
import dev.namecard.app.shared.ui.ThemeMode
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

// 인프라(공통): 사용자가 고른 화면 모드를 폰 안(SharedPreferences)에 둔다. 계정과 상관없는 폰 설정이라 서버에 보내지 않는다.
class ThemeModeStore(context: Context) {
    private val prefs = context.getSharedPreferences("display", Context.MODE_PRIVATE)
    private val current = MutableStateFlow(ThemeMode.fromSaved(prefs.getString(KEY, null)))

    val mode: StateFlow<ThemeMode> = current.asStateFlow()

    fun set(mode: ThemeMode) {
        prefs.edit().putString(KEY, mode.name).apply()
        current.value = mode
    }

    private companion object {
        const val KEY = "theme_mode"
    }
}
