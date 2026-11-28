package dev.namecard.app.notices.domain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class KakaoTargetTest {
    @Test
    fun picks_chat_screen_and_skips_send_to_me_screen() {
        val names = listOf(
            "com.kakao.talk.activity.RecentExcludeIntentFilterActivity",
            "com.kakao.talk.activity.MemoChatConnectActivity",
        )
        assertEquals("com.kakao.talk.activity.RecentExcludeIntentFilterActivity", pickKakaoChatTarget(names))
    }

    @Test
    fun single_screen_is_picked() {
        assertEquals("a.ShareActivity", pickKakaoChatTarget(listOf("a.ShareActivity", "a.ShareActivity")))
    }

    @Test
    fun falls_back_to_chooser_when_not_exactly_one_chat_screen() {
        assertNull(pickKakaoChatTarget(emptyList()))
        assertNull(pickKakaoChatTarget(listOf("a.MemoChatConnectActivity")))
        assertNull(pickKakaoChatTarget(listOf("a.ShareActivity", "a.OtherShareActivity")))
    }
}
