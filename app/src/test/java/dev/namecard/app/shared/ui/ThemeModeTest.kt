package dev.namecard.app.shared.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ThemeModeTest {
    @Test
    fun `폰 설정 따름은 폰의 어두운 모드를 그대로 따른다`() {
        assertTrue(ThemeMode.SYSTEM.isDark(systemDark = true))
        assertFalse(ThemeMode.SYSTEM.isDark(systemDark = false))
    }

    @Test
    fun `라이트와 다크는 폰 설정과 상관없이 고정된다`() {
        assertFalse(ThemeMode.LIGHT.isDark(systemDark = true))
        assertTrue(ThemeMode.DARK.isDark(systemDark = false))
    }

    @Test
    fun `저장된 값이 없거나 모르는 값이면 폰 설정을 따른다`() {
        assertEquals(ThemeMode.SYSTEM, ThemeMode.fromSaved(null))
        assertEquals(ThemeMode.SYSTEM, ThemeMode.fromSaved("BLUE"))
        assertEquals(ThemeMode.DARK, ThemeMode.fromSaved("DARK"))
    }
}
