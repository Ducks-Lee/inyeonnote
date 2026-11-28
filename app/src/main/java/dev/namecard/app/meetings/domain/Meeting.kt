package dev.namecard.app.meetings.domain

import java.time.Duration
import java.time.Instant

// 도메인 계층: 회의 기록과 입력 규칙, 기기 캘린더에 쓸 내용, 저장소와 캘린더 약속(인터페이스).
// 원본은 서버에 두고 기기 캘린더에는 사본을 쓴다. 어느 캘린더의 몇 번 일정인지는 폰 안에만 둔다.

const val MAX_TITLE = 200
const val MAX_BODY = 20000
const val MAX_SUMMARY = 5000
const val MAX_ATTENDEES = 50
val MAX_DURATION: Duration = Duration.ofDays(7)

data class Meeting(
    val id: String,
    val title: String,
    val startsAt: Instant,
    val endsAt: Instant,
    val timeZone: String,
    val body: String,
    val summary: String,
    val attendeeIds: List<String>,
    val version: Int,
) {
    val draft: MeetingDraft get() = MeetingDraft(title, startsAt, endsAt, timeZone, body, summary, attendeeIds)
}

/** 사용자가 쓴 회의 내용. 서버에 보낼 때도 이 모양이다. */
data class MeetingDraft(
    val title: String,
    val startsAt: Instant,
    val endsAt: Instant,
    val timeZone: String,
    val body: String = "",
    val summary: String = "",
    val attendeeIds: List<String> = emptyList(),
)

/** 입력에서 걸린 칸. field는 서버와 같은 이름(title, ends_at, attendee_ids 등). */
data class MeetingProblem(val field: String, val message: String)

/** 저장 전에 폰에서 먼저 확인한다. 서버도 같은 규칙으로 다시 확인한다(참석자 1명 이상은 화면 규칙). */
fun checkMeeting(draft: MeetingDraft): List<MeetingProblem> {
    val problems = mutableListOf<MeetingProblem>()
    val title = draft.title.trim()
    if (title.isEmpty()) problems += MeetingProblem("title", "제목을 입력해 주세요")
    else if (title.length > MAX_TITLE) problems += MeetingProblem("title", "제목은 ${MAX_TITLE}자까지 쓸 수 있습니다")
    if (draft.endsAt.isBefore(draft.startsAt)) {
        problems += MeetingProblem("ends_at", "끝나는 시각이 시작 시각보다 앞입니다")
    } else if (Duration.between(draft.startsAt, draft.endsAt) > MAX_DURATION) {
        problems += MeetingProblem("ends_at", "회의 시간은 7일을 넘을 수 없습니다")
    }
    if (draft.body.length > MAX_BODY) problems += MeetingProblem("body", "내용은 ${MAX_BODY}자까지 쓸 수 있습니다")
    if (draft.summary.length > MAX_SUMMARY) problems += MeetingProblem("summary", "요약은 ${MAX_SUMMARY}자까지 쓸 수 있습니다")
    val attendees = draft.attendeeIds.distinct()
    if (attendees.isEmpty()) problems += MeetingProblem("attendee_ids", "참석자를 한 명 이상 골라 주세요")
    else if (attendees.size > MAX_ATTENDEES) problems += MeetingProblem("attendee_ids", "참석자는 ${MAX_ATTENDEES}명까지 넣을 수 있습니다")
    return problems
}

/** 회의 고치기. null인 칸은 그대로 둔다. */
data class MeetingChanges(
    val title: String? = null,
    val startsAt: Instant? = null,
    val endsAt: Instant? = null,
    val timeZone: String? = null,
    val body: String? = null,
    val summary: String? = null,
    val attendeeIds: List<String>? = null,
) {
    companion object {
        /** before와 after에서 달라진 칸만 담는다. */
        fun between(before: MeetingDraft, after: MeetingDraft) = MeetingChanges(
            title = after.title.takeIf { it != before.title },
            startsAt = after.startsAt.takeIf { it != before.startsAt },
            endsAt = after.endsAt.takeIf { it != before.endsAt },
            timeZone = after.timeZone.takeIf { it != before.timeZone },
            body = after.body.takeIf { it != before.body },
            summary = after.summary.takeIf { it != before.summary },
            attendeeIds = after.attendeeIds.takeIf { it.sorted() != before.attendeeIds.sorted() },
        )
    }

    val isEmpty: Boolean
        get() = listOf(title, startsAt, endsAt, timeZone, body, summary, attendeeIds).all { it == null }
}

sealed class MeetingError(message: String, cause: Throwable? = null) : Exception(message, cause) {
    class Invalid(val problems: List<MeetingProblem>, message: String) : MeetingError(message)
    class ChangedElsewhere(message: String) : MeetingError(message)
    class NotFound(message: String) : MeetingError(message)
    /** 같은 요청 번호로 만든 회의가 그 뒤 지워졌다(앞 요청은 성공했다). 다시 보내지 않는다. */
    class Gone(message: String) : MeetingError(message)
    class Network(cause: Throwable) : MeetingError("서버에 연결하지 못했습니다", cause)
    class Server(val status: Int, message: String) : MeetingError(message)
}

/** 회의 기록 저장소. 데이터 계층이 서버 통신으로 구현한다. 실패는 MeetingError로 던진다. */
interface MeetingRepository {
    /** 내 회의(최근 회의부터). cardId가 있으면 그 명함이 참석한 회의만. */
    suspend fun list(cardId: String? = null): List<Meeting>
    suspend fun get(id: String): Meeting
    /** requestKey가 같은 요청은 서버가 한 번만 처리한다(응답을 못 받아 다시 보낼 때). */
    suspend fun create(draft: MeetingDraft, requestKey: String): Meeting
    suspend fun update(id: String, changes: MeetingChanges, expectedVersion: Int): Meeting
    suspend fun delete(id: String)
}

// --- 기기 캘린더 ---

/** 일정을 쓸 수 있는 기기 캘린더 하나. */
data class CalendarChoice(
    val id: Long,
    val accountName: String,
    val accountType: String,
    val displayName: String,
    val syncEvents: Boolean,
) {
    /** 이 폰에만 저장되는 캘린더인지. 구글캘린더 웹이나 다른 폰에서는 보이지 않는다. */
    val phoneOnly: Boolean get() = accountType == LOCAL_ACCOUNT_TYPE || !syncEvents

    /**
     * 화면에 보일 캘린더 이름. 일부 제조사 폰은 폰 전용 캘린더 이름에
     * "calendar_displayname_local" 같은 내부 이름을 그대로 넣어 두므로 쉬운 이름으로 바꾼다.
     */
    val label: String get() = if (looksInternal(displayName)) "이 폰 캘린더" else displayName

    /** 화면에 보일 계정 이름. 내부 이름이면 비워 둔다. */
    val accountLabel: String get() = if (looksInternal(accountName)) "" else accountName

    companion object {
        private val INTERNAL_NAME = Regex("^[a-z]+(_[a-z]+)+$")
        private fun looksInternal(name: String) = name.isBlank() || INTERNAL_NAME.matches(name)

        const val LOCAL_ACCOUNT_TYPE = "LOCAL" // CalendarContract.ACCOUNT_TYPE_LOCAL
    }
}

/** 기기 캘린더에 쓸 일정 내용. */
data class CalendarEvent(
    val title: String,
    val description: String,
    val startsAt: Instant,
    val endsAt: Instant,
    val timeZone: String,
)

/**
 * 회의를 캘린더 일정으로. 기본은 제목과 참석자 이름만 넣고, 요약은 사용자가 고를 때만 넣는다.
 * 본문(직접 쓴 회의 내용)은 넣지 않는다. 캘린더는 다른 사람과 공유될 수 있기 때문이다.
 */
fun calendarEventOf(meeting: MeetingDraft, attendeeNames: List<String>, includeSummary: Boolean): CalendarEvent {
    val lines = mutableListOf<String>()
    if (attendeeNames.isNotEmpty()) lines += "참석자: " + attendeeNames.joinToString(", ")
    if (includeSummary && meeting.summary.isNotBlank()) lines += "요약: " + meeting.summary.trim()
    return CalendarEvent(meeting.title.trim(), lines.joinToString("\n"), meeting.startsAt, meeting.endsAt, meeting.timeZone)
}

/** 기기 캘린더 약속. 데이터 계층이 기기 캘린더(CalendarContract)로 구현한다. 권한이 없거나 실패하면 Result 실패. */
interface MeetingCalendar {
    fun writableCalendars(): Result<List<CalendarChoice>>
    /** 일정을 쓰고 일정 번호를 돌려준다. */
    fun insert(calendarId: Long, event: CalendarEvent): Result<Long>
    /** 일정을 고친다. 일정이 없으면(캘린더 앱에서 지움) false. */
    fun update(eventId: Long, event: CalendarEvent): Result<Boolean>
    fun delete(eventId: Long): Result<Boolean>
}

/** 회의와 기기 캘린더 일정의 연결. 그 폰에서만 뜻이 있어 서버에 보내지 않는다. */
data class CalendarLink(val meetingId: String, val calendarId: Long, val eventId: Long, val includeSummary: Boolean)

/** 폰 안에 연결을 보관하는 곳. 데이터 계층이 구현한다. */
interface CalendarLinkStore {
    fun get(meetingId: String): CalendarLink?
    fun put(link: CalendarLink)
    fun remove(meetingId: String)
}
