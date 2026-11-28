package dev.namecard.app.meetings.data

import android.content.Context
import dev.namecard.app.meetings.domain.CalendarLink
import dev.namecard.app.meetings.domain.CalendarLinkStore

// 데이터 계층: 회의와 기기 캘린더 일정의 연결을 폰 안(SharedPreferences)에 둔다.
// 일정 번호는 그 폰에서만 뜻이 있어 서버에 보내지 않는다. 앱을 지우면 함께 지워진다.

class PrefsCalendarLinkStore(context: Context) : CalendarLinkStore {
    private val prefs = context.getSharedPreferences("meeting_calendar_links", Context.MODE_PRIVATE)

    // 값 모양: "캘린더 번호:일정 번호:요약 포함(1 또는 0)"
    override fun get(meetingId: String): CalendarLink? {
        val parts = prefs.getString(meetingId, null)?.split(':') ?: return null
        val calendarId = parts.getOrNull(0)?.toLongOrNull() ?: return null
        val eventId = parts.getOrNull(1)?.toLongOrNull() ?: return null
        return CalendarLink(meetingId, calendarId, eventId, includeSummary = parts.getOrNull(2) == "1")
    }

    override fun put(link: CalendarLink) {
        prefs.edit().putString(link.meetingId, "${link.calendarId}:${link.eventId}:${if (link.includeSummary) 1 else 0}").apply()
    }

    override fun remove(meetingId: String) {
        prefs.edit().remove(meetingId).apply()
    }
}
