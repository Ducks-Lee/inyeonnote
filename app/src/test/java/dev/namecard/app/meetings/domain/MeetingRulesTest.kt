package dev.namecard.app.meetings.domain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Duration
import java.time.Instant

class MeetingRulesTest {
    private val t0 = Instant.parse("2026-12-01T05:00:00Z")
    private fun draft(
        title: String = "단가 협의",
        end: Instant = t0.plus(Duration.ofHours(1)),
        attendees: List<String> = listOf("c1"),
        summary: String = "",
    ) = MeetingDraft(title, t0, end, "Asia/Seoul", body = "견적", summary = summary, attendeeIds = attendees)

    private fun fields(d: MeetingDraft) = checkMeeting(d).map { it.field }

    @Test
    fun valid_draft_has_no_problems() {
        assertEquals(emptyList<String>(), fields(draft()))
        assertEquals(emptyList<String>(), fields(draft(end = t0))) // 시작과 끝이 같아도 된다
    }

    @Test
    fun collects_problems() {
        assertEquals(listOf("title", "ends_at", "attendee_ids"), fields(draft(title = " ", end = t0.minusSeconds(60), attendees = emptyList())))
        assertEquals(listOf("ends_at"), fields(draft(end = t0.plus(Duration.ofDays(7)).plusSeconds(1))))
        assertEquals(listOf("title"), fields(draft(title = "가".repeat(201))))
        assertEquals(listOf("attendee_ids"), fields(draft(attendees = (1..51).map { "c$it" })))
    }

    @Test
    fun calendar_event_has_title_and_names_and_summary_only_when_chosen() {
        val d = draft(summary = " 다음 주 견적 ")
        val plain = calendarEventOf(d, listOf("김민수", "이영희"), includeSummary = false)
        assertEquals("단가 협의", plain.title)
        assertEquals("참석자: 김민수, 이영희", plain.description)
        assertFalse(plain.description.contains("견적")) // 회의 내용(본문)은 넣지 않는다
        val withSummary = calendarEventOf(d, listOf("김민수"), includeSummary = true)
        assertEquals("참석자: 김민수\n요약: 다음 주 견적", withSummary.description)
    }

    @Test
    fun changes_contain_only_changed_fields() {
        val before = draft()
        val after = before.copy(title = "새 제목", attendeeIds = listOf("c1"))
        val changes = MeetingChanges.between(before, after)
        assertEquals("새 제목", changes.title)
        assertNull(changes.attendeeIds)
        assertNull(changes.body)
        assertTrue(MeetingChanges.between(before, before).isEmpty)
        assertEquals(listOf("c2"), MeetingChanges.between(before, before.copy(attendeeIds = listOf("c2"))).attendeeIds)
    }

    @Test
    fun phone_only_calendars() {
        assertTrue(CalendarChoice(1, "내 폰", CalendarChoice.LOCAL_ACCOUNT_TYPE, "내 캘린더", syncEvents = true).phoneOnly)
        assertTrue(CalendarChoice(2, "a@gmail.com", "com.google", "숨김", syncEvents = false).phoneOnly)
        assertFalse(CalendarChoice(3, "a@gmail.com", "com.google", "a@gmail.com", syncEvents = true).phoneOnly)
    }
}
