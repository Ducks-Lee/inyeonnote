package dev.namecard.app.calendar.data

import android.content.ContentResolver
import android.content.ContentUris
import android.content.ContentValues
import android.provider.CalendarContract

// 데이터 계층: 기기 캘린더(CalendarContract) 읽기·쓰기

data class WritableCalendar(
    val id: Long,
    val accountName: String,
    val accountType: String,   // 구글 계정이면 "com.google"
    val displayName: String,
    val syncEvents: Boolean,   // 서버와 동기화하는 캘린더인지
)

class DeviceCalendar(private val resolver: ContentResolver) {

    // 캘린더 제공자는 권한 회수 등으로 예외를 던질 수 있다. 앱이 죽지 않게 결과 값(Result)으로 돌려준다.

    /** 일정을 쓸 수 있는(기여자 권한 이상) 캘린더 목록. 읽기 권한이 필요하다. */
    fun writableCalendars(): Result<List<WritableCalendar>> = runCatching {
        val projection = arrayOf(
            CalendarContract.Calendars._ID,
            CalendarContract.Calendars.ACCOUNT_NAME,
            CalendarContract.Calendars.ACCOUNT_TYPE,
            CalendarContract.Calendars.CALENDAR_DISPLAY_NAME,
            CalendarContract.Calendars.SYNC_EVENTS,
        )
        val result = mutableListOf<WritableCalendar>()
        resolver.query(
            CalendarContract.Calendars.CONTENT_URI,
            projection,
            "${CalendarContract.Calendars.CALENDAR_ACCESS_LEVEL} >= ?",
            arrayOf(CalendarContract.Calendars.CAL_ACCESS_CONTRIBUTOR.toString()),
            null,
        )?.use { c ->
            while (c.moveToNext()) {
                result += WritableCalendar(
                    id = c.getLong(0),
                    accountName = c.getString(1).orEmpty(),
                    accountType = c.getString(2).orEmpty(),
                    displayName = c.getString(3).orEmpty(),
                    syncEvents = c.getInt(4) == 1,
                )
            }
        }
        result
    }

    /** 일정을 쓰고 일정 번호를 돌려준다. 쓰기 권한이 필요하다. */
    fun insertEvent(
        calendarId: Long,
        title: String,
        startMillis: Long,
        endMillis: Long,
        timeZone: String,
        description: String = "",
    ): Result<Long> = runCatching {
        val values = eventValues(title, startMillis, endMillis, timeZone, description).apply {
            put(CalendarContract.Events.CALENDAR_ID, calendarId)
        }
        resolver.insert(CalendarContract.Events.CONTENT_URI, values)?.lastPathSegment?.toLongOrNull()
            ?: error("캘린더가 일정 번호를 돌려주지 않았습니다")
    }

    /** 일정 내용을 고친다. 고친 줄 수(일정이 없으면 0)를 돌려준다. */
    fun updateEvent(
        eventId: Long,
        title: String,
        startMillis: Long,
        endMillis: Long,
        timeZone: String,
        description: String = "",
    ): Result<Int> = runCatching {
        resolver.update(
            ContentUris.withAppendedId(CalendarContract.Events.CONTENT_URI, eventId),
            eventValues(title, startMillis, endMillis, timeZone, description),
            null,
            null,
        )
    }

    private fun eventValues(title: String, startMillis: Long, endMillis: Long, timeZone: String, description: String) =
        ContentValues().apply {
            put(CalendarContract.Events.TITLE, title)
            put(CalendarContract.Events.DESCRIPTION, description)
            put(CalendarContract.Events.DTSTART, startMillis)
            put(CalendarContract.Events.DTEND, endMillis)
            put(CalendarContract.Events.EVENT_TIMEZONE, timeZone)
        }

    /** 일정을 지운다. 지운 줄 수를 돌려준다. */
    fun deleteEvent(eventId: Long): Result<Int> = runCatching {
        resolver.delete(ContentUris.withAppendedId(CalendarContract.Events.CONTENT_URI, eventId), null, null)
    }
}
