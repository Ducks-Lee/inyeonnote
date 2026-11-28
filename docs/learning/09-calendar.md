# 기기 캘린더에 일정 쓰기

## 이 프로젝트에서 어디에 쓰나

회의 기록을 저장하면 앱이 기기 캘린더에 일정을 쓴다. 구글 계정에 속한 캘린더를 고르고 그 계정의 동기화가 켜져 있으면 구글캘린더에도 보인다.

## 핵심 개념

1. **CalendarContract**: 안드로이드가 기기의 캘린더 데이터를 열어 주는 창구. 캘린더 목록, 일정, 참석자를 표처럼 읽고 쓴다.
2. **권한 두 개**: 캘린더 목록을 보여 주려면 읽기 권한, 일정을 쓰려면 쓰기 권한이 필요하다.
3. **어느 캘린더에 쓸지 고르게 한다**: 기기에는 계정별로 캘린더가 여러 개 있다. 기기 전용 캘린더에 쓰면 구글캘린더에 안 보인다. 사용자가 고르고, 저장 전에 계정 이름과 캘린더 이름을 보여 준다.
4. **필수 값**: 캘린더 번호, 시작 시각(`DTSTART`), 시간대, 종료 시각(`DTEND`). 반복 일정이면 종료 시각 대신 길이(`DURATION`)를 쓴다.
5. **원본은 앱 서버**: 캘린더 일정은 사본이다. 일정 번호를 저장해 두면 나중에 고치거나 지울 수 있다. 일정 번호는 그 기기 안에서만 의미가 있으므로 기기별로 저장한다.
6. **초대가 아니다**: 아래 예시는 참석자 이름을 제목에 넣을 뿐이다. 상대에게 캘린더 초대가 가지 않는다.

## 코드 예시

쓸 수 있는 캘린더 목록 읽기:

```kotlin
val projection = arrayOf(
    CalendarContract.Calendars._ID,
    CalendarContract.Calendars.ACCOUNT_NAME,
    CalendarContract.Calendars.CALENDAR_DISPLAY_NAME,
)
context.contentResolver.query(
    CalendarContract.Calendars.CONTENT_URI, projection,
    "${CalendarContract.Calendars.CALENDAR_ACCESS_LEVEL} >= ?",
    arrayOf(CalendarContract.Calendars.CAL_ACCESS_CONTRIBUTOR.toString()),
    null,
)?.use { cursor ->   // 다 읽으면 닫는다
    while (cursor.moveToNext()) {
        val id = cursor.getLong(0)
        val account = cursor.getString(1)
        val name = cursor.getString(2)
        // 목록에 추가
    }
}
```

일정 쓰기(기본은 제목과 참석자만):

```kotlin
val values = ContentValues().apply {
    put(CalendarContract.Events.CALENDAR_ID, calendarId)
    put(CalendarContract.Events.TITLE, "회의: 홍길동(가나다상사)")
    put(CalendarContract.Events.DTSTART, startMillis)
    put(CalendarContract.Events.DTEND, endMillis)
    put(CalendarContract.Events.EVENT_TIMEZONE, "Asia/Seoul")
}
val uri = context.contentResolver.insert(CalendarContract.Events.CONTENT_URI, values)
val eventId = uri?.lastPathSegment?.toLong()   // 회의 기록에 저장해 둔다
```

## 더 볼 공식 문서

- [캘린더 제공자 안내](https://developer.android.com/identity/providers/calendar-provider)
- [기술 결정 기록: 캘린더 연동](../decisions/004-calendar.md)
