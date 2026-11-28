package dev.namecard.app.notices.domain

import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardFields
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class NoticeTest {
    private val a = NoticeRecipient("a", "김민수 · A회사", "010-0111-1111")
    private val b = NoticeRecipient("b", "이영희", null)
    private val c = NoticeRecipient("c", "박준호", "010-0333-3333")

    @Test
    fun recipient_uses_first_mobile_number_and_name_with_company() {
        val r = noticeRecipientOf(Card("c1", CardFields(name = "김민수", company = "A회사", phones = listOf("02-023-4567", "010-0111-2222")), 1))
        assertEquals(NoticeRecipient("c1", "김민수 · A회사", "010-0111-2222"), r)
        assertNull(noticeRecipientOf(Card("c2", CardFields(name = "이영희", phones = listOf("02-023-4567")), 1)).smsNumber)
    }

    @Test
    fun check_before_sending() {
        assertEquals("받을 사람을 한 명 이상 골라 주세요", checkNotice("글", emptyList(), NoticeChannel.SMS))
        assertEquals("보낼 글을 써 주세요", checkNotice("  ", listOf(a), NoticeChannel.SMS))
        assertEquals("글은 ${NOTICE_MAX_LENGTH}자까지 쓸 수 있습니다", checkNotice("가".repeat(NOTICE_MAX_LENGTH + 1), listOf(a), NoticeChannel.SMS))
        assertEquals("고른 사람 중 휴대폰 번호가 있는 사람이 없어 문자로 보낼 수 없습니다", checkNotice("글", listOf(b), NoticeChannel.SMS))
        // 카카오톡은 휴대폰 번호가 없어도 된다
        assertNull(checkNotice("글", listOf(b), NoticeChannel.KAKAO))
        assertNull(checkNotice("글", listOf(a, b), NoticeChannel.SMS))
    }

    @Test
    fun sms_goes_one_by_one_and_asks_only_after_returning() {
        var s = NoticeSession(NoticeChannel.SMS, "글", listOf(a, b, c))
        assertEquals(listOf(b), s.smsUnreachable)
        assertEquals(a, s.nextSms)

        s = s.smsOpened("a")
        assertNull(s.nextSms) // 돌아오기 전에는 다음 사람을 열지 않는다
        assertNull(s.askingRecipient) // 돌아오기 전에는 묻지 않는다

        s = s.returnedFromSms()
        assertEquals(a, s.askingRecipient)
        assertNull(s.nextSms)

        s = s.answer(wasSent = true)
        assertEquals(setOf("a"), s.sent)
        assertEquals(c, s.nextSms) // 휴대폰 번호가 없는 b는 건너뛴다

        s = s.smsOpened("c").returnedFromSms().answer(wasSent = false)
        assertEquals(setOf("a"), s.sent)
        assertNull(s.nextSms)
        assertEquals("3명 중 1명에게 보냈다고 체크했습니다.", s.progressText)
    }

    @Test
    fun failing_to_open_sms_lets_the_same_person_be_tried_again() {
        val s = NoticeSession(NoticeChannel.SMS, "글", listOf(a, c)).smsOpened("a").smsOpenFailed("a")
        assertEquals(a, s.nextSms)
        assertNull(s.returnedFromSms().askingRecipient)
    }

    @Test
    fun sent_check_can_be_changed_by_hand_and_unknown_ids_are_ignored() {
        var s = NoticeSession(NoticeChannel.KAKAO, "글", listOf(a, b))
        s = s.toggleSent("b").toggleSent("x")
        assertEquals(setOf("b"), s.sent)
        s = s.toggleSent("b")
        assertEquals(emptySet<String>(), s.sent)
    }

    @Test
    fun kakao_names_are_one_per_line_in_chosen_order() {
        val s = NoticeSession(NoticeChannel.KAKAO, "글", listOf(c, a)).kakaoShareOpened()
        assertEquals("박준호\n김민수 · A회사", s.kakaoNames)
        assertEquals(true, s.kakaoOpened)
    }
}
