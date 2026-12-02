package dev.namecard.app.shared.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SettingsItemTest {
    @Test
    fun settings_lists_theme_export_and_account_in_order() {
        assertEquals(listOf("화면 모드", "파일로 내보내기", "계정"), SettingsItem.entries.map { it.label })
    }

    @Test
    fun theme_row_shows_the_chosen_mode() {
        ThemeMode.entries.forEach { mode -> assertEquals(mode.label, SettingsItem.THEME_MODE.summary(mode)) }
    }

    @Test
    fun every_row_has_a_summary() {
        SettingsItem.entries.forEach { item -> assertTrue(item.summary(ThemeMode.SYSTEM).isNotBlank()) }
    }
}
