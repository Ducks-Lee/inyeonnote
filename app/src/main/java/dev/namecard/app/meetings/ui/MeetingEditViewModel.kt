package dev.namecard.app.meetings.ui

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.RequestKeyMemory
import dev.namecard.app.cards.domain.RequestKeys
import dev.namecard.app.meetings.domain.CalendarChoice
import dev.namecard.app.meetings.domain.CalendarLink
import dev.namecard.app.meetings.domain.CalendarLinkStore
import dev.namecard.app.meetings.domain.Meeting
import dev.namecard.app.meetings.domain.MeetingCalendar
import dev.namecard.app.meetings.domain.MeetingChanges
import dev.namecard.app.meetings.domain.MeetingDraft
import dev.namecard.app.meetings.domain.MeetingError
import dev.namecard.app.meetings.domain.MeetingProblem
import dev.namecard.app.meetings.domain.MeetingRepository
import dev.namecard.app.meetings.domain.calendarEventOf
import dev.namecard.app.meetings.domain.checkMeeting
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.Clock
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.ZoneId
import java.time.temporal.ChronoUnit
import java.util.UUID

// 화면 계층: 회의 기록 쓰기·고치기 화면의 상태와 동작.
// 흐름(docs/flows.md 4번): 참석자 고르기 → 제목·시간·내용 → 캘린더에도 쓸지 → 캘린더 고르기 → 저장 → 결과 두 줄.
// 서버 저장이 실패하면 캘린더에는 쓰지 않는다. 서버 저장은 됐는데 캘린더가 실패하면 캘린더만 다시 쓸 수 있다.

/** 캘린더 쓰기 결과. 앱 저장 결과와 따로 보여 준다. */
sealed interface CalendarOutcome {
    data object NotRequested : CalendarOutcome
    data class Written(val calendarName: String, val phoneOnly: Boolean) : CalendarOutcome
    data object Updated : CalendarOutcome
    /** 캘린더 앱에서 일정을 지웠다. 연결을 지우고, 원하면 다시 쓸 수 있다. */
    data object EventMissing : CalendarOutcome
    data class Failed(val reason: String) : CalendarOutcome
}

data class SaveResult(val meetingId: String, val calendar: CalendarOutcome)

/** 사용자가 고칠 수 있는 회의 칸. 처음 연 때(또는 마지막 저장)와 비교해 바뀐 것이 있는지 본다. */
data class MeetingFields(
    val title: String,
    val date: LocalDate,
    val startTime: LocalTime,
    val endTime: LocalTime,
    val endDayOffset: Long,
    val body: String,
    val summary: String,
    val attendeeIds: Set<String>,
    // 저장할 때 적용되는 캘린더 선택. 켜 두고 나가면 사라지므로 함께 비교한다
    val writeCalendar: Boolean,
    val includeSummary: Boolean,
)

data class MeetingEditState(
    val meetingId: String? = null, // 고치기 화면이면 회의 번호
    val loading: Boolean = false,
    val error: String? = null,
    val cards: List<Card> = emptyList(),
    val existing: Meeting? = null,
    val title: String = "",
    val date: LocalDate,
    val startTime: LocalTime,
    val endTime: LocalTime,
    // 끝나는 날이 시작한 날보다 며칠 뒤인지. 자정을 넘긴 회의(23시–1시)를 고칠 때 끝 날짜를 잃지 않게 한다
    val endDayOffset: Long = 0,
    val body: String = "",
    val summary: String = "",
    val attendeeIds: Set<String> = emptySet(),
    val problems: List<MeetingProblem> = emptyList(),
    // 캘린더
    val link: CalendarLink? = null, // 이 폰에서 이미 쓴 일정(고치기 화면)
    val writeCalendar: Boolean = false,
    val calendars: List<CalendarChoice>? = null, // null: 아직 불러오지 않음
    val calendarError: String? = null,
    /** 안드로이드가 캘린더 권한 창을 더 띄우지 않는 상태. 화면에 [설정 열기]를 보인다. */
    val calendarBlocked: Boolean = false,
    val calendarId: Long? = null,
    val includeSummary: Boolean = false,
    // 저장
    val saving: Boolean = false,
    val stale: Boolean = false, // 다른 곳에서 먼저 고쳐 저장이 거절됨(409). 최신 내용을 불러와야 저장할 수 있다
    val result: SaveResult? = null,
    val deleted: Boolean = false,
    val deleteMessage: String? = null,
    /** 비교 기준 칸. 새 회의는 처음 연 때, 고치기는 불러온 때, 저장한 뒤에는 저장한 내용. null이면 아직 기준이 없다. */
    val baseline: MeetingFields? = null,
) {
    val fields: MeetingFields get() =
        MeetingFields(title, date, startTime, endTime, endDayOffset, body, summary, attendeeIds, writeCalendar, includeSummary)
    /**
     * 저장하지 않고 나가면 사라질 내용이 있는지. 지운 뒤에는 묻지 않는다.
     * 불러오는 중에도 기준이 있으면(새 회의, 충돌 뒤 최신 불러오기) 고친 내용을 지키려고 비교한다.
     */
    val hasUnsavedChanges: Boolean get() = !deleted && baseline != null && fields != baseline
    /** 명함 목록을 다 불러왔는데 한 장도 없다. 참석자를 고를 수 없으니 먼저 명함을 추가하라고 알린다. */
    val noCards: Boolean get() = !loading && error == null && cards.isEmpty()
    val isNew: Boolean get() = existing == null
    /** 고치기 화면인데 회의를 불러오지 못한 상태. 이때 저장하면 새 회의가 생기므로 막는다. */
    val notLoaded: Boolean get() = meetingId != null && existing == null
    val canSave: Boolean get() = !saving && !loading && !notLoaded && !stale
    val chosenCalendar: CalendarChoice? get() = calendars?.firstOrNull { it.id == calendarId }
    fun problem(field: String): String? = problems.firstOrNull { it.field == field }?.message
}

class MeetingEditViewModel(
    private val meetingId: String?, // null이면 새 회의
    preselectedCardId: String?, // 명함 화면에서 들어오면 그 사람을 참석자로 미리 고른다
    private val meetings: MeetingRepository,
    private val cards: CardRepository,
    private val calendar: MeetingCalendar,
    private val links: CalendarLinkStore,
    saved: SavedStateHandle,
    newKey: () -> String = { UUID.randomUUID().toString() },
    private val io: CoroutineDispatcher = Dispatchers.IO,
    private val zone: ZoneId = ZoneId.systemDefault(),
    clock: Clock = Clock.systemDefaultZone(),
) : ViewModel() {
    // 저장 요청 번호. 응답을 못 받아 다시 누르면 같은 번호로 보내 회의가 두 개 생기지 않게 한다.
    // 앱이 정리됐다 다시 떠도 남도록 SavedStateHandle에 둔다
    private val keys = RequestKeys(SavedKeyMemory(saved), newKey)

    private val _state: MutableStateFlow<MeetingEditState>
    val state: StateFlow<MeetingEditState>

    init {
        // 새 회의의 기본 시각: 다음 정각부터 1시간
        val start = LocalDateTime.now(clock.withZone(zone)).truncatedTo(ChronoUnit.HOURS).plusHours(1)
        // 23시에 시작하면 1시간 뒤가 다음 날 0시라 끝이 시작보다 앞선다. 같은 날 23:59로 맞춘다
        val end = start.toLocalTime().plusHours(1).let { if (it.isBefore(start.toLocalTime())) LAST_MINUTE else it }
        _state = MutableStateFlow(
            MeetingEditState(
                meetingId = meetingId,
                date = start.toLocalDate(),
                startTime = start.toLocalTime(),
                endTime = end,
                attendeeIds = setOfNotNull(preselectedCardId),
            ).let { it.copy(baseline = if (meetingId == null) it.fields else null) },
        )
        state = _state
        load()
    }

    fun load() {
        _state.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            val cardList = try {
                cards.list()
            } catch (e: CardError) {
                _state.update { it.copy(loading = false, error = "명함 목록을 불러오지 못했습니다: ${e.message}") }
                return@launch
            }
            _state.update { it.copy(cards = cardList) }
            if (meetingId == null) {
                _state.update { it.copy(loading = false) }
                return@launch
            }
            try {
                val meeting = meetings.get(meetingId)
                val link = links.get(meeting.id)
                _state.update {
                    it.filledFrom(meeting).copy(
                        loading = false,
                        stale = false,
                        link = link,
                        includeSummary = link?.includeSummary ?: false,
                    ).let { loaded -> loaded.copy(baseline = loaded.fields) }
                }
            } catch (e: MeetingError) {
                _state.update { it.copy(loading = false, error = e.message) }
            }
        }
    }

    /**
     * 409 뒤 최신 내용을 불러온다. 사용자가 이 화면에서 바꾼 칸은 그대로 두고, 바꾸지 않은 칸만 최신 내용으로 채운다.
     * 판 번호도 최신으로 바뀌어 다시 저장할 수 있다.
     */
    fun reloadLatest() {
        val before = _state.value
        val old = before.existing ?: return load()
        _state.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            val fresh = try {
                meetings.get(old.id)
            } catch (e: MeetingError) {
                _state.update { it.copy(loading = false, error = e.message) }
                return@launch
            }
            val cardList = try { cards.list() } catch (e: CardError) { _state.value.cards }
            _state.update { now ->
                val base = now.filledFrom(old) // 불러온 그대로의 칸
                val latest = now.filledFrom(fresh)
                val timesEdited = base.date != now.date || base.startTime != now.startTime ||
                    base.endTime != now.endTime || base.endDayOffset != now.endDayOffset
                latest.copy(
                    loading = false,
                    stale = false,
                    baseline = latest.fields.copy(writeCalendar = now.baseline?.writeCalendar ?: false,
                        includeSummary = now.baseline?.includeSummary ?: false), // 최신 내용과 다른 칸이 남아 있으면 아직 저장 전이다
                    cards = cardList,
                    title = if (now.title != base.title) now.title else latest.title,
                    body = if (now.body != base.body) now.body else latest.body,
                    summary = if (now.summary != base.summary) now.summary else latest.summary,
                    attendeeIds = if (now.attendeeIds != base.attendeeIds) now.attendeeIds else latest.attendeeIds,
                    date = if (timesEdited) now.date else latest.date,
                    startTime = if (timesEdited) now.startTime else latest.startTime,
                    endTime = if (timesEdited) now.endTime else latest.endTime,
                    endDayOffset = if (timesEdited) now.endDayOffset else latest.endDayOffset,
                )
            }
        }
    }

    /** 회의 하나로 화면 칸(제목, 날짜·시각, 본문, 요약, 참석자)과 기준 회의(existing)를 채운다. */
    private fun MeetingEditState.filledFrom(meeting: Meeting): MeetingEditState {
        val start = LocalDateTime.ofInstant(meeting.startsAt, zone)
        val end = LocalDateTime.ofInstant(meeting.endsAt, zone)
        return copy(
            existing = meeting,
            title = meeting.title,
            date = start.toLocalDate(),
            startTime = start.toLocalTime(),
            endTime = end.toLocalTime(),
            endDayOffset = ChronoUnit.DAYS.between(start.toLocalDate(), end.toLocalDate()),
            body = meeting.body,
            summary = meeting.summary,
            attendeeIds = meeting.attendeeIds.toSet(),
        )
    }

    // --- 입력 ---

    /** 공유 창을 열지 못했다. */
    fun shareFailed() = _state.update { it.copy(error = "회의 기록을 보낼 앱을 열지 못했습니다.") }

    fun changeTitle(v: String) = _state.update { it.copy(title = v, problems = it.problems.without("title")) }
    fun changeBody(v: String) = _state.update { it.copy(body = v, problems = it.problems.without("body")) }
    fun changeSummary(v: String) = _state.update { it.copy(summary = v, problems = it.problems.without("summary")) }
    fun changeDate(v: LocalDate) = _state.update { it.copy(date = v) }
    fun changeStart(v: LocalTime) = _state.update {
        if (it.endDayOffset > 0) {
            // 자정을 넘긴 회의: 끝은 그대로 두고, 끝이 시작보다 늦어지면 같은 날 회의로 본다
            return@update it.copy(startTime = v, endDayOffset = overnightOffset(v, it.endTime, it.endDayOffset),
                problems = it.problems.without("ends_at"))
        }
        // 시작을 옮기면 회의 길이를 유지하도록 끝도 함께 옮긴다(같은 날 안에서)
        val length = java.time.Duration.between(it.startTime, it.endTime)
        val end = if (length.isNegative) v.plusHours(1) else v.plus(length)
        it.copy(startTime = v, endTime = if (end.isBefore(v)) LAST_MINUTE else end,
            problems = it.problems.without("ends_at"))
    }
    fun changeEnd(v: LocalTime) = _state.update {
        it.copy(endTime = v, endDayOffset = overnightOffset(it.startTime, v, it.endDayOffset),
            problems = it.problems.without("ends_at"))
    }
    fun toggleAttendee(cardId: String) = _state.update {
        val ids = if (cardId in it.attendeeIds) it.attendeeIds - cardId else it.attendeeIds + cardId
        it.copy(attendeeIds = ids, problems = it.problems.without("attendee_ids"))
    }

    // --- 캘린더 ---

    /** "캘린더에도 쓰기"를 켜고 끈다. 켤 때는 화면이 권한을 먼저 받은 뒤 부른다. */
    fun setWriteCalendar(on: Boolean) {
        _state.update { if (on) it.copy(writeCalendar = true, calendarBlocked = false, calendarError = null) else it.copy(writeCalendar = false) }
        if (on && _state.value.calendars == null) loadCalendars()
    }

    /**
     * 권한을 받지 못했을 때. 회의 기록은 캘린더 없이 저장할 수 있다.
     * @param blocked 안드로이드가 권한 창을 더 띄우지 않아 폰 설정에서 켜야 하는 상태
     */
    fun calendarPermissionDenied(blocked: Boolean = false) = _state.update {
        it.copy(
            writeCalendar = false,
            calendarBlocked = blocked,
            calendarError = if (blocked) {
                "캘린더 권한이 꺼져 있어 회의 기록만 저장합니다. 폰 설정에서 캘린더 권한을 켜면 일정도 쓸 수 있습니다."
            } else {
                "캘린더 권한이 없어 회의 기록만 저장합니다"
            },
        )
    }

    fun loadCalendars() {
        viewModelScope.launch {
            withContext(io) { calendar.writableCalendars() }
                .onSuccess { list ->
                    _state.update {
                        it.copy(
                            calendars = list,
                            // 동기화되는 구글 캘린더를 먼저 고른다(구글캘린더 웹에도 보이게)
                            calendarId = it.calendarId ?: preferredCalendar(list)?.id,
                            calendarError = if (list.isEmpty()) "일정을 쓸 수 있는 캘린더가 없어 회의 기록만 저장합니다" else null,
                            writeCalendar = it.writeCalendar && list.isNotEmpty(),
                        )
                    }
                }
                .onFailure { e ->
                    _state.update { it.copy(writeCalendar = false, calendarError = "캘린더 목록을 읽지 못했습니다: ${e.message}") }
                }
        }
    }

    fun chooseCalendar(id: Long) = _state.update { it.copy(calendarId = id) }
    fun setIncludeSummary(on: Boolean) = _state.update { it.copy(includeSummary = on) }

    // --- 저장 ---

    private fun currentDraft(s: MeetingEditState): MeetingDraft {
        // 날짜·시각을 건드리지 않았으면 저장된 시각을 그대로 보낸다. 일광절약시간이 끝나 같은 시각이 두 번 있는 날에
        // 다시 계산하면 한 시간 어긋날 수 있다
        val loaded = s.existing?.let { m -> s.filledFrom(m) }
        val timesUntouched = loaded != null && loaded.date == s.date && loaded.startTime == s.startTime &&
            loaded.endTime == s.endTime && loaded.endDayOffset == s.endDayOffset
        val start = if (timesUntouched) s.existing!!.startsAt else s.date.atTime(s.startTime).atZone(zone).toInstant()
        val end = if (timesUntouched) {
            s.existing!!.endsAt
        } else {
            s.date.plusDays(s.endDayOffset).atTime(s.endTime).atZone(zone).toInstant()
        }
        return MeetingDraft(
            title = s.title.trim(),
            startsAt = start,
            endsAt = end,
            timeZone = s.existing?.timeZone ?: zone.id,
            body = s.body,
            summary = s.summary,
            // 지워진 명함은 고를 수 없으니 뺀다(목록에 없는 번호를 보내면 서버가 거절한다)
            attendeeIds = s.attendeeIds.filter { id -> s.cards.any { it.id == id } }.sorted(),
        )
    }

    fun save() {
        val s = _state.value
        if (!s.canSave) return
        val draft = currentDraft(s)
        val problems = checkMeeting(draft)
        if (problems.isNotEmpty()) {
            _state.update { it.copy(problems = problems) }
            return
        }
        _state.update { it.copy(saving = true, error = null, problems = emptyList()) }
        viewModelScope.launch {
            val existing = s.existing
            val meeting = try {
                if (existing == null) {
                    meetings.create(draft, keys.forAction(meetingContent(draft))).also { keys.clear() }
                } else {
                    val changes = MeetingChanges.between(existing.draft, draft)
                    if (changes.isEmpty) existing else meetings.update(existing.id, changes, existing.version)
                }
            } catch (e: MeetingError) {
                _state.update {
                    it.copy(
                        saving = false,
                        error = saveErrorMessage(e),
                        stale = e is MeetingError.ChangedElsewhere,
                        problems = (e as? MeetingError.Invalid)?.problems.orEmpty(),
                    )
                }
                return@launch
            }
            // 저장을 누른 때의 캘린더 선택(s)으로 쓴다. 응답을 기다리는 동안 바뀐 선택은 쓰지 않는다
            val outcome = writeCalendar(meeting, s)
            // 저장을 누른 때의 칸이 저장됐다. 응답을 기다리는 동안 더 고친 칸은 아직 저장 전으로 남는다
            // 캘린더에 쓰고 나면 "캘린더에도 쓰기"가 꺼지므로 그 값은 지금 상태를 기준으로 삼는다
            _state.update {
                it.copy(saving = false, existing = meeting, baseline = s.fields.copy(writeCalendar = it.writeCalendar),
                    result = SaveResult(meeting.id, outcome))
            }
        }
    }

    /** 서버 저장은 됐는데 캘린더 쓰기가 실패했을 때 캘린더만 다시 쓴다. */
    fun retryCalendar() {
        val meeting = _state.value.existing ?: return
        if (_state.value.saving) return
        _state.update { it.copy(saving = true) }
        viewModelScope.launch {
            val outcome = writeCalendar(meeting, _state.value)
            _state.update { it.copy(saving = false, result = SaveResult(meeting.id, outcome)) }
        }
    }

    /** 결과를 본 뒤 고치기를 이어 갈 때. */
    fun resultShown() = _state.update { it.copy(result = null) }

    private suspend fun writeCalendar(meeting: Meeting, s: MeetingEditState): CalendarOutcome {
        val names = meeting.attendeeIds.mapNotNull { id -> s.cards.firstOrNull { it.id == id }?.fields?.displayName }
        val link = links.get(meeting.id)
        if (link != null) {
            // 이 폰에서 이미 쓴 일정이면 고친다(앱에서 캘린더로 한 방향만 맞춘다)
            val event = calendarEventOf(meeting.draft, names, link.includeSummary)
            return withContext(io) { calendar.update(link.eventId, event) }.fold(
                onSuccess = { found ->
                    if (found) {
                        CalendarOutcome.Updated
                    } else {
                        links.remove(meeting.id)
                        _state.update { it.copy(link = null) }
                        CalendarOutcome.EventMissing
                    }
                },
                onFailure = { CalendarOutcome.Failed(it.message ?: "알 수 없는 오류") },
            )
        }
        if (!s.writeCalendar) return CalendarOutcome.NotRequested
        val chosen = s.chosenCalendar ?: return CalendarOutcome.Failed("캘린더를 고르지 않았습니다")
        val event = calendarEventOf(meeting.draft, names, s.includeSummary)
        return withContext(io) { calendar.insert(chosen.id, event) }.fold(
            onSuccess = { eventId ->
                val newLink = CalendarLink(meeting.id, chosen.id, eventId, s.includeSummary)
                links.put(newLink)
                _state.update { it.copy(link = newLink, writeCalendar = false) }
                CalendarOutcome.Written(chosen.label, chosen.phoneOnly)
            },
            onFailure = { CalendarOutcome.Failed(it.message ?: "알 수 없는 오류") },
        )
    }

    // --- 삭제 ---

    /** 회의 기록을 지운다. 이 폰에서 쓴 캘린더 일정이 있으면 함께 지운다. */
    fun delete() {
        val meeting = _state.value.existing ?: return
        if (_state.value.saving) return
        _state.update { it.copy(saving = true, error = null) }
        viewModelScope.launch {
            try {
                meetings.delete(meeting.id)
            } catch (e: MeetingError) {
                if (e !is MeetingError.NotFound) {
                    _state.update { it.copy(saving = false, error = "지우지 못했습니다: ${e.message}") }
                    return@launch
                }
            }
            val link = links.get(meeting.id)
            val message = if (link == null) {
                null
            } else {
                links.remove(meeting.id)
                withContext(io) { calendar.delete(link.eventId) }.fold(
                    onSuccess = { null },
                    onFailure = { "회의 기록은 지웠지만 캘린더 일정은 지우지 못했습니다. 캘린더 앱에서 지워 주세요" },
                )
            }
            _state.update { it.copy(saving = false, deleted = true, deleteMessage = message) }
        }
    }

    private fun saveErrorMessage(e: MeetingError): String = when (e) {
        is MeetingError.Invalid -> e.message ?: "입력을 확인해 주세요"
        is MeetingError.ChangedElsewhere -> "다른 곳에서 먼저 고쳤습니다. 최신 내용을 불러온 뒤 다시 저장해 주세요"
        is MeetingError.Gone -> "이 회의 기록은 저장된 뒤 지워졌습니다"
        is MeetingError.Network -> "서버에 연결하지 못했습니다. 다시 저장을 누르면 같은 요청으로 보냅니다"
        else -> e.message ?: "저장하지 못했습니다"
    }
}

private val LAST_MINUTE: LocalTime = LocalTime.of(23, 59)

/** 자정을 넘긴 회의만 끝을 다음 날로 둔다. 원래 같은 날 회의였거나 끝이 시작보다 늦어지면 같은 날로 본다. */
private fun overnightOffset(start: LocalTime, end: LocalTime, current: Long): Long =
    if (current > 0 && !end.isAfter(start)) current else 0

/**
 * 기본 캘린더: 구글 계정의 기본 캘린더 → 그 밖의 구글 캘린더 → 그 밖의 동기화 캘린더 → 아무거나.
 * 구글 계정에는 "가족"처럼 다른 사람과 함께 쓰는 캘린더도 있어서, 계정 이름과 같은 이름의 기본 캘린더를 먼저 고른다.
 */
internal fun preferredCalendar(list: List<CalendarChoice>): CalendarChoice? =
    list.firstOrNull { !it.phoneOnly && it.accountType == "com.google" && it.displayName == it.accountName }
        ?: list.firstOrNull { !it.phoneOnly && it.accountType == "com.google" }
        ?: list.firstOrNull { !it.phoneOnly }
        ?: list.firstOrNull()

private fun List<MeetingProblem>.without(field: String) = filterNot { it.field == field }

// 요청 번호를 정할 때 쓰는 내용. 내용이 같으면 같은 번호로 다시 보낸다
private fun meetingContent(d: MeetingDraft): List<String> =
    listOf("meeting", d.title, d.startsAt.toString(), d.endsAt.toString(), d.timeZone, d.body, d.summary) + d.attendeeIds

private class SavedKeyMemory(private val saved: SavedStateHandle) : RequestKeyMemory {
    override var key: String?
        get() = saved["meetingRequestKey"]
        set(value) { saved["meetingRequestKey"] = value }
    override var contentTag: String?
        get() = saved["meetingRequestKeyTag"]
        set(value) { saved["meetingRequestKeyTag"] = value }
}
