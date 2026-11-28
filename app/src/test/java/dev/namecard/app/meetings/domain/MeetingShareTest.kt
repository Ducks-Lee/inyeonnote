package dev.namecard.app.meetings.domain

import org.junit.Assert.assertEquals
import org.junit.Test
import java.time.Instant

class MeetingShareTest {
    private fun meeting(start: String, end: String, summary: String = "요약 글", body: String = "내용 글") = Meeting(
        id = "m1", title = " 신제품 회의 ", startsAt = Instant.parse(start), endsAt = Instant.parse(end),
        timeZone = "Asia/Seoul", body = body, summary = summary, attendeeIds = listOf("c1"), version = 1,
    )

    @Test
    fun same_day_meeting_with_summary_only() {
        val text = meetingShareText(meeting("2026-12-01T05:00:00Z", "2026-12-01T06:00:00Z"), listOf("김민수", " "), true, false)
        assertEquals("신제품 회의\n일시: 2026년 12월 1일 (화) 14:00–15:00\n참석자: 김민수\n\n요약\n요약 글", text)
    }

    @Test
    fun meeting_crossing_midnight_shows_end_date_and_body_when_chosen() {
        val text = meetingShareText(meeting("2026-12-01T14:00:00Z", "2026-12-01T16:00:00Z"), emptyList(), false, true)
        assertEquals("신제품 회의\n일시: 2026년 12월 1일 (화) 23:00 – 2026년 12월 2일 (수) 01:00\n\n회의 내용\n내용 글", text)
    }

    @Test
    fun blank_summary_and_body_are_left_out_even_when_chosen() {
        val m = meeting("2026-12-01T05:00:00Z", "2026-12-01T06:00:00Z", summary = " ", body = "")
        assertEquals("신제품 회의\n일시: 2026년 12월 1일 (화) 14:00–15:00\n참석자: 김민수", meetingShareText(m, listOf("김민수"), true, true))
    }
}
