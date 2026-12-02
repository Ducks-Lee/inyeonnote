package dev.namecard.app.shared.ui

// 도메인(공통 화면 규칙): 앱 화면을 밝게 볼지 어둡게 볼지. 사용자가 [더보기] > [화면 모드]에서 고른다.

// help는 고르는 창에서 이름 아래 작게 보이는 설명(없으면 null)
enum class ThemeMode(val label: String, val help: String? = null) {
    SYSTEM("시스템 모드", "폰의 다크 모드 설정을 따릅니다"),
    LIGHT("라이트 모드"),
    DARK("다크 모드"),
    ;

    /** 폰이 지금 어두운 모드인지(systemDark)를 받아, 앱을 어둡게 그릴지 정한다. */
    fun isDark(systemDark: Boolean): Boolean = when (this) {
        SYSTEM -> systemDark
        LIGHT -> false
        DARK -> true
    }

    companion object {
        /** 저장된 이름을 읽는다. 없거나 모르는 값이면 폰 설정을 따른다. */
        fun fromSaved(name: String?): ThemeMode = entries.firstOrNull { it.name == name } ?: SYSTEM
    }
}
