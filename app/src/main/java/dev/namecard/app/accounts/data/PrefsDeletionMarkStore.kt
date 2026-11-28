package dev.namecard.app.accounts.data

import android.content.Context
import dev.namecard.app.accounts.domain.DeletionMarkStore

// 데이터 계층: 계정 삭제 진행 표시(로그인 토큰의 지문)를 폰 안(SharedPreferences)에 둔다.
// 삭제 요청을 보내기 전에 쓰므로, 응답 전에 앱이 꺼져도 남도록 바로 디스크에 쓴다(commit).

class PrefsDeletionMarkStore(context: Context) : DeletionMarkStore {
    private val prefs = context.applicationContext.getSharedPreferences("account_deletion", Context.MODE_PRIVATE)

    override fun load(): String? = prefs.getString(KEY, null)

    override fun save(mark: String) {
        prefs.edit().putString(KEY, mark).commit()
    }

    override fun clear() {
        prefs.edit().remove(KEY).commit()
    }

    private companion object {
        const val KEY = "pending_token_mark"
    }
}
