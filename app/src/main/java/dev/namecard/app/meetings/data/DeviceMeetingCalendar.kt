package dev.namecard.app.meetings.data

import dev.namecard.app.calendar.data.DeviceCalendar
import dev.namecard.app.meetings.domain.CalendarChoice
import dev.namecard.app.meetings.domain.CalendarEvent
import dev.namecard.app.meetings.domain.MeetingCalendar

// 데이터 계층: 회의 기록의 캘린더 약속을 기기 캘린더 읽기·쓰기(calendar/data/DeviceCalendar.kt)로 구현한다.

class DeviceMeetingCalendar(private val calendar: DeviceCalendar) : MeetingCalendar {
    override fun writableCalendars(): Result<List<CalendarChoice>> = calendar.writableCalendars().map { list ->
        list.map { CalendarChoice(it.id, it.accountName, it.accountType, it.displayName, it.syncEvents) }
    }

    override fun insert(calendarId: Long, event: CalendarEvent): Result<Long> = calendar.insertEvent(
        calendarId, event.title, event.startsAt.toEpochMilli(), event.endsAt.toEpochMilli(), event.timeZone, event.description,
    )

    override fun update(eventId: Long, event: CalendarEvent): Result<Boolean> = calendar.updateEvent(
        eventId, event.title, event.startsAt.toEpochMilli(), event.endsAt.toEpochMilli(), event.timeZone, event.description,
    ).map { it > 0 }

    override fun delete(eventId: Long): Result<Boolean> = calendar.deleteEvent(eventId).map { it > 0 }
}
