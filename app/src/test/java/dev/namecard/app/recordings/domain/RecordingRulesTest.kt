package dev.namecard.app.recordings.domain

import org.junit.Assert.assertEquals
import org.junit.Test

class RecordingRulesTest {
    @Test
    fun insert_into_empty_summary() {
        assertEquals(SummaryInsert.Changed("## 핵심 결정"), insertSummary("  ", "## 핵심 결정\n"))
    }

    @Test
    fun insert_keeps_user_text_and_appends() {
        assertEquals(SummaryInsert.Changed("내가 쓴 메모\n\n## 할 일"), insertSummary("내가 쓴 메모\n", "## 할 일"))
    }

    @Test
    fun insert_twice_does_nothing() {
        assertEquals(SummaryInsert.AlreadyThere, insertSummary("메모\n\n## 할 일", "## 할 일"))
        assertEquals(SummaryInsert.AlreadyThere, insertSummary("메모", "  "))
    }

    @Test
    fun insert_refuses_when_too_long() {
        assertEquals(SummaryInsert.TooLong, insertSummary("가".repeat(MEETING_SUMMARY_MAX - 5), "나".repeat(10)))
        val fits = insertSummary("가".repeat(MEETING_SUMMARY_MAX - 12), "나".repeat(10))
        assertEquals(MEETING_SUMMARY_MAX, (fits as SummaryInsert.Changed).summary.length)
    }

    @Test
    fun elapsed_text() {
        assertEquals("0:05", elapsedText(5))
        assertEquals("12:30", elapsedText(750))
        assertEquals("1:02:03", elapsedText(3723))
    }

    @Test
    fun unknown_status_is_failed() {
        assertEquals(RecordingStatus.SUMMARIZING, RecordingStatus.of("summarizing"))
        assertEquals(RecordingStatus.FAILED, RecordingStatus.of("새 상태"))
    }
}
