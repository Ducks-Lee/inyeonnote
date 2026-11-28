package dev.namecard.app.meetings.ui

import androidx.lifecycle.SavedStateHandle
import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.ui.FakeCardRepository
import dev.namecard.app.meetings.domain.CalendarChoice
import dev.namecard.app.meetings.domain.CalendarEvent
import dev.namecard.app.meetings.domain.CalendarLink
import dev.namecard.app.meetings.domain.CalendarLinkStore
import dev.namecard.app.meetings.domain.Meeting
import dev.namecard.app.meetings.domain.MeetingCalendar
import dev.namecard.app.meetings.domain.MeetingChanges
import dev.namecard.app.meetings.domain.MeetingDraft
import dev.namecard.app.meetings.domain.MeetingError
import dev.namecard.app.meetings.domain.MeetingRepository
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.time.Clock
import java.time.Instant
import java.time.LocalTime
import java.time.ZoneId

private class FakeMeetings : MeetingRepository {
    val saved = mutableMapOf<String, Meeting>()
    val createKeys = mutableListOf<String>()
    val updates = mutableListOf<MeetingChanges>()
    var nextError: MeetingError? = null
    private var count = 0

    private fun failIfSet() {
        nextError?.let { nextError = null; throw it }
    }

    override suspend fun list(cardId: String?) = saved.values.filter { cardId == null || cardId in it.attendeeIds }
    override suspend fun get(id: String) = saved[id] ?: throw MeetingError.NotFound("없음")
    override suspend fun create(draft: MeetingDraft, requestKey: String): Meeting {
        createKeys += requestKey
        failIfSet()
        val m = Meeting("m${++count}", draft.title, draft.startsAt, draft.endsAt, draft.timeZone, draft.body, draft.summary, draft.attendeeIds, 1)
        saved[m.id] = m
        return m
    }

    override suspend fun update(id: String, changes: MeetingChanges, expectedVersion: Int): Meeting {
        updates += changes
        failIfSet()
        val m = saved.getValue(id)
        val updated = m.copy(title = changes.title ?: m.title, summary = changes.summary ?: m.summary, version = m.version + 1)
        saved[id] = updated
        return updated
    }

    override suspend fun delete(id: String) {
        failIfSet()
        saved.remove(id) ?: throw MeetingError.NotFound("없음")
    }
}

private class FakeCalendar : MeetingCalendar {
    var calendars = listOf(
        CalendarChoice(1, "내 폰", CalendarChoice.LOCAL_ACCOUNT_TYPE, "폰 캘린더", true),
        CalendarChoice(2, "me@gmail.com", "com.google", "me@gmail.com", true),
    )
    val inserted = mutableListOf<Pair<Long, CalendarEvent>>()
    val updated = mutableListOf<Pair<Long, CalendarEvent>>()
    val deleted = mutableListOf<Long>()
    var failNext: Boolean = false
    var eventExists = true

    private fun <T> result(value: T): Result<T> =
        if (failNext) { failNext = false; Result.failure(SecurityException("권한 없음")) } else Result.success(value)

    override fun writableCalendars() = result(calendars)
    override fun insert(calendarId: Long, event: CalendarEvent) = result(100L + inserted.size).onSuccess { inserted += calendarId to event }
    override fun update(eventId: Long, event: CalendarEvent) = result(eventExists).onSuccess { updated += eventId to event }
    override fun delete(eventId: Long) = result(true).onSuccess { deleted += eventId }
}

private class FakeLinks : CalendarLinkStore {
    val links = mutableMapOf<String, CalendarLink>()
    override fun get(meetingId: String) = links[meetingId]
    override fun put(link: CalendarLink) { links[link.meetingId] = link }
    override fun remove(meetingId: String) { links.remove(meetingId) }
}

@OptIn(ExperimentalCoroutinesApi::class)
class MeetingEditViewModelTest {
    private val dispatcher = UnconfinedTestDispatcher()
    private val cards = FakeCardRepository()
    private val meetings = FakeMeetings()
    private val calendar = FakeCalendar()
    private val links = FakeLinks()
    private val zone = ZoneId.of("Asia/Seoul")
    private val clock = Clock.fixed(Instant.parse("2026-12-01T04:30:00Z"), zone) // 한국 시각 13:30
    private var keyCount = 0

    @Before fun setUp() {
        Dispatchers.setMain(dispatcher)
        cards.cards["c1"] = Card("c1", CardFields(name = "김민수"), 1)
        cards.cards["c2"] = Card("c2", CardFields(name = "이영희"), 1)
    }

    @After fun tearDown() = Dispatchers.resetMain()

    private fun vm(id: String? = null, cardId: String? = "c1", saved: SavedStateHandle = SavedStateHandle()) =
        MeetingEditViewModel(id, cardId, meetings, cards, calendar, links, saved, { "key-${++keyCount}" }, dispatcher, zone, clock)

    @Test
    fun new_meeting_defaults_to_next_hour_with_preselected_attendee() {
        val s = vm().state.value
        assertEquals(LocalTime.of(14, 0), s.startTime)
        assertEquals(LocalTime.of(15, 0), s.endTime)
        assertEquals(setOf("c1"), s.attendeeIds)
        assertEquals(2, s.cards.size)
    }

    @Test
    fun tells_to_add_a_card_first_when_there_are_no_cards() {
        assertEquals(false, vm().state.value.noCards)
        cards.cards.clear()
        assertTrue(vm(cardId = null).state.value.noCards)
    }

    @Test
    fun checks_before_sending() {
        val model = vm(cardId = null)
        model.save()
        val fields = model.state.value.problems.map { it.field }
        assertEquals(listOf("title", "attendee_ids"), fields)
        assertTrue(meetings.createKeys.isEmpty())
    }

    @Test
    fun saves_and_writes_calendar_with_names_only() {
        val model = vm()
        model.changeTitle("단가 협의")
        model.changeBody("비밀 견적 내용")
        model.toggleAttendee("c2")
        model.setWriteCalendar(true)
        assertEquals(2L, model.state.value.calendarId) // 동기화되는 구글 캘린더를 먼저 고른다
        model.save()
        val result = model.state.value.result!!
        assertEquals(CalendarOutcome.Written("me@gmail.com", phoneOnly = false), result.calendar)
        val saved = meetings.saved.getValue(result.meetingId)
        assertEquals(Instant.parse("2026-12-01T05:00:00Z"), saved.startsAt)
        assertEquals("Asia/Seoul", saved.timeZone)
        assertEquals(listOf("c1", "c2"), saved.attendeeIds)
        val event = calendar.inserted.single().second
        assertEquals("참석자: 김민수, 이영희", event.description)
        assertEquals(CalendarLink(saved.id, 2, 100, false), links.get(saved.id))
    }

    @Test
    fun server_failure_writes_nothing_to_calendar_and_retry_uses_same_key() {
        val model = vm()
        model.changeTitle("단가 협의")
        model.setWriteCalendar(true)
        meetings.nextError = MeetingError.Network(RuntimeException("끊김"))
        model.save()
        assertNotNull(model.state.value.error)
        assertTrue(calendar.inserted.isEmpty())
        model.save()
        assertEquals(listOf("key-1", "key-1"), meetings.createKeys)
        assertNotNull(model.state.value.result)
    }

    @Test
    fun calendar_failure_keeps_app_save_and_can_retry_calendar_only() {
        val model = vm()
        model.changeTitle("단가 협의")
        model.setWriteCalendar(true)
        calendar.failNext = true
        model.save()
        assertTrue(model.state.value.result!!.calendar is CalendarOutcome.Failed)
        assertEquals(1, meetings.saved.size)
        model.resultShown()
        model.retryCalendar()
        assertTrue(model.state.value.result!!.calendar is CalendarOutcome.Written)
        assertEquals(1, meetings.createKeys.size) // 서버에는 다시 보내지 않았다
    }

    @Test
    fun calendar_permission_denied_saves_meeting_only() {
        val model = vm()
        model.calendarPermissionDenied()
        model.changeTitle("단가 협의")
        model.save()
        assertEquals(CalendarOutcome.NotRequested, model.state.value.result!!.calendar)
        assertNotNull(model.state.value.calendarError)
    }

    @Test
    fun blocked_calendar_permission_points_to_settings_and_clears_when_turned_on() {
        val model = vm()
        model.calendarPermissionDenied(blocked = true)
        assertTrue(model.state.value.calendarBlocked)
        assertTrue(model.state.value.calendarError!!.contains("설정"))
        assertFalse(model.state.value.writeCalendar)

        model.setWriteCalendar(true) // 설정에서 켜고 돌아와 다시 켬
        assertFalse(model.state.value.calendarBlocked)
    }

    @Test
    fun editing_linked_meeting_updates_event_or_reports_missing() {
        val first = vm()
        first.changeTitle("단가 협의")
        first.setWriteCalendar(true)
        first.save()
        val id = first.state.value.result!!.meetingId

        val edit = vm(id = id)
        assertNotNull(edit.state.value.link)
        edit.changeTitle("단가 협의 2차")
        edit.save()
        assertEquals(CalendarOutcome.Updated, edit.state.value.result!!.calendar)
        assertEquals("단가 협의 2차", meetings.updates.single().title)
        assertEquals("단가 협의 2차", calendar.updated.single().second.title)

        calendar.eventExists = false
        val again = vm(id = id)
        again.changeSummary("요약")
        again.save()
        assertEquals(CalendarOutcome.EventMissing, again.state.value.result!!.calendar)
        assertNull(links.get(id))
    }

    @Test
    fun delete_removes_linked_event() {
        val first = vm()
        first.changeTitle("단가 협의")
        first.setWriteCalendar(true)
        first.save()
        val id = first.state.value.result!!.meetingId
        val model = vm(id = id)
        model.delete()
        assertTrue(model.state.value.deleted)
        assertNull(model.state.value.deleteMessage)
        assertEquals(listOf(100L), calendar.deleted)
        assertNull(links.get(id))
        assertTrue(meetings.saved.isEmpty())
    }

    @Test
    fun default_end_stays_on_same_day_late_at_night() {
        // 한국 시각 22:30에 열면 시작 23:00, 끝은 다음 날 0시가 아니라 23:59
        val late = Clock.fixed(Instant.parse("2026-12-01T13:30:00Z"), zone)
        val s = MeetingEditViewModel(null, "c1", meetings, cards, calendar, links, SavedStateHandle(),
            { "k" }, dispatcher, zone, late).state.value
        assertEquals(LocalTime.of(23, 0), s.startTime)
        assertEquals(LocalTime.of(23, 59), s.endTime)
    }

    @Test
    fun editing_overnight_meeting_keeps_end_date() {
        val m = Meeting("m9", "야간 점검", Instant.parse("2026-12-01T14:00:00Z"), Instant.parse("2026-12-01T16:00:00Z"),
            "Asia/Seoul", "", "", listOf("c1"), 1) // 한국 시각 23:00–다음 날 01:00
        meetings.saved[m.id] = m
        val model = vm(id = m.id)
        assertEquals(1L, model.state.value.endDayOffset)
        model.changeTitle("야간 점검 2")
        model.save()
        assertNotNull(model.state.value.result)
        assertEquals(null, meetings.updates.single().endsAt) // 끝 시각은 바뀌지 않았다
        model.resultShown()
        model.changeEnd(LocalTime.of(1, 30)) // 여전히 다음 날
        assertEquals(1L, model.state.value.endDayOffset)
        model.changeEnd(LocalTime.of(23, 30)) // 시작보다 늦으면 같은 날 회의
        assertEquals(0L, model.state.value.endDayOffset)
    }

    @Test
    fun load_failure_blocks_save_until_reloaded() {
        val model = vm(id = "없는번호")
        assertTrue(model.state.value.notLoaded)
        model.changeTitle("새 제목")
        model.save()
        assertTrue(meetings.createKeys.isEmpty())
        assertTrue(meetings.updates.isEmpty())
    }

    @Test
    fun google_calendar_is_preferred_over_other_synced_calendars() {
        val list = listOf(
            CalendarChoice(1, "내 폰", CalendarChoice.LOCAL_ACCOUNT_TYPE, "폰 캘린더", true),
            CalendarChoice(3, "work", "com.microsoft.exchange", "회사", true),
            CalendarChoice(2, "me@gmail.com", "com.google", "me@gmail.com", true),
        )
        assertEquals(2L, preferredCalendar(list)?.id)
        assertEquals(3L, preferredCalendar(list.dropLast(1))?.id)
        assertEquals(1L, preferredCalendar(list.take(1))?.id)
    }

    @Test
    fun account_default_calendar_is_preferred_over_shared_family_calendar() {
        // 폰에서 본 실제 순서: 폰 전용, 가족(공유), 계정 기본 캘린더
        val list = listOf(
            CalendarChoice(1, "account_name_local", CalendarChoice.LOCAL_ACCOUNT_TYPE, "calendar_displayname_local", true),
            CalendarChoice(4, "me@gmail.com", "com.google", "가족", true),
            CalendarChoice(5, "me@gmail.com", "com.google", "me@gmail.com", true),
        )
        assertEquals(5L, preferredCalendar(list)?.id)
        assertEquals(4L, preferredCalendar(list.dropLast(1))?.id)
    }

    @Test
    fun internal_calendar_names_are_shown_in_plain_words() {
        val local = CalendarChoice(1, "account_name_local", CalendarChoice.LOCAL_ACCOUNT_TYPE, "calendar_displayname_local", true)
        assertEquals("이 폰 캘린더", local.label)
        assertEquals("", local.accountLabel)
        val family = CalendarChoice(4, "me@gmail.com", "com.google", "가족", true)
        assertEquals("가족", family.label)
        assertEquals("me@gmail.com", family.accountLabel)
    }

    @Test
    fun conflict_then_reload_latest_keeps_my_edits_and_takes_the_rest() {
        val m = Meeting("m7", "단가 협의", Instant.parse("2026-12-01T05:00:00Z"), Instant.parse("2026-12-01T06:00:00Z"),
            "Asia/Seoul", "", "", listOf("c1"), 1)
        meetings.saved[m.id] = m
        val model = vm(id = m.id)
        model.changeTitle("단가 협의 2차")
        // 그사이 다른 폰에서 요약을 고쳤다
        meetings.saved[m.id] = m.copy(summary = "다른 폰에서 쓴 요약", version = 2)
        meetings.nextError = MeetingError.ChangedElsewhere("먼저 고침")
        model.save()
        assertTrue(model.state.value.stale)
        assertTrue(!model.state.value.canSave)

        model.reloadLatest()
        val s = model.state.value
        assertTrue(!s.stale)
        assertEquals("단가 협의 2차", s.title) // 내가 고친 칸은 남는다
        assertEquals("다른 폰에서 쓴 요약", s.summary) // 고치지 않은 칸은 최신 내용
        assertEquals(2, s.existing!!.version)
        model.save()
        val sent = meetings.updates.last()
        assertEquals("단가 협의 2차", sent.title)
        assertNull(sent.summary)
    }

    @Test
    fun untouched_times_are_sent_as_stored_even_in_repeated_dst_hour() {
        val ny = ZoneId.of("America/New_York")
        // 2026-11-01 01:30은 두 번 있다. 저장된 것은 두 번째(표준시) 01:30–02:00
        val m = Meeting("m8", "새벽 점검", Instant.parse("2026-11-01T06:30:00Z"), Instant.parse("2026-11-01T07:00:00Z"),
            "America/New_York", "", "", listOf("c1"), 1)
        meetings.saved[m.id] = m
        val model = MeetingEditViewModel(m.id, null, meetings, cards, calendar, links, SavedStateHandle(),
            { "k" }, dispatcher, ny, clock)
        model.changeTitle("새벽 점검 2")
        model.save()
        val sent = meetings.updates.single()
        assertNull(sent.startsAt) // 다시 계산하지 않아 한 시간 당겨지지 않는다
        assertNull(sent.endsAt)
    }

    @Test
    fun new_meeting_asks_before_leaving_only_after_something_changed() {
        val model = vm()
        assertFalse(model.state.value.hasUnsavedChanges) // 미리 고른 참석자만 있는 처음 상태
        model.changeBody("l by")
        assertTrue(model.state.value.hasUnsavedChanges)
        model.changeBody("")
        assertFalse(model.state.value.hasUnsavedChanges) // 다시 처음과 같아지면 묻지 않는다
        model.toggleAttendee("c2")
        assertTrue(model.state.value.hasUnsavedChanges)
    }

    @Test
    fun saved_or_loaded_meeting_is_not_unsaved_until_edited_again() {
        val first = vm()
        first.changeTitle("단가 협의")
        first.save()
        assertFalse(first.state.value.hasUnsavedChanges) // 저장한 내용이 새 기준
        first.changeTitle("단가 협의 2차")
        assertTrue(first.state.value.hasUnsavedChanges)

        val edit = vm(id = first.state.value.result!!.meetingId)
        assertFalse(edit.state.value.hasUnsavedChanges) // 불러온 그대로
        edit.changeStart(LocalTime.of(16, 0))
        assertTrue(edit.state.value.hasUnsavedChanges)
    }

    @Test
    fun meeting_that_failed_to_load_does_not_ask_before_leaving() {
        val model = vm(id = "없는번호")
        assertFalse(model.state.value.hasUnsavedChanges)
    }

    @Test
    fun turning_on_calendar_counts_as_unsaved_until_saved() {
        val model = vm()
        model.changeTitle("단가 협의")
        model.save()
        assertFalse(model.state.value.hasUnsavedChanges)
        model.setWriteCalendar(true)
        assertTrue(model.state.value.hasUnsavedChanges) // 저장할 때 적용되는 선택이라 나가면 사라진다
        model.save()
        assertNotNull(links.get(model.state.value.result!!.meetingId))
        assertFalse(model.state.value.hasUnsavedChanges) // 일정을 쓰고 스위치가 꺼져도 저장 전으로 보지 않는다
    }

    @Test
    fun edits_are_still_protected_while_loading() {
        val s = vm().state.value
        val edited = s.copy(body = "고친 내용", loading = true) // 새 회의에서 명함 목록을 불러오는 중, 또는 충돌 뒤 다시 불러오는 중
        assertTrue(edited.hasUnsavedChanges)
    }
}
