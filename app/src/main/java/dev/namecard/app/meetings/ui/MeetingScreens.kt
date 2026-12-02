package dev.namecard.app.meetings.ui

import dev.namecard.app.shared.openAppSettings
import dev.namecard.app.shared.isPermissionBlocked
import androidx.activity.compose.BackHandler
import android.Manifest
import android.app.DatePickerDialog
import android.app.TimePickerDialog
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import dev.namecard.app.shared.ui.Button
import androidx.compose.material3.Card
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dev.namecard.app.meetings.domain.Meeting
import dev.namecard.app.meetings.domain.meetingShareText
import dev.namecard.app.shared.LeaveWithoutSavingDialog
import dev.namecard.app.shared.shareText
import java.time.ZoneId
import java.time.format.DateTimeFormatter

// 화면 계층: 회의 목록, 명함 화면의 "이 사람과 한 회의", 회의 쓰기·고치기.

private val CALENDAR_PERMISSIONS = arrayOf(Manifest.permission.READ_CALENDAR, Manifest.permission.WRITE_CALENDAR)
private val DATE = DateTimeFormatter.ofPattern("yyyy년 M월 d일 (E)")
private val TIME = DateTimeFormatter.ofPattern("HH:mm")
private val WHEN = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm")

private fun Meeting.whenText(zone: ZoneId = ZoneId.systemDefault()): String = WHEN.format(startsAt.atZone(zone))

@OptIn(ExperimentalMaterial3Api::class)
@Composable
// onBack이 없으면(아래쪽 [회의] 탭의 첫 화면) 뒤로 버튼을 두지 않는다
fun MeetingListScreen(viewModel: MeetingListViewModel, onBack: (() -> Unit)?, onOpen: (String) -> Unit, onAdd: () -> Unit) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { viewModel.refresh() }
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("회의 기록") },
                navigationIcon = { if (onBack != null) TextButton(onClick = onBack) { Text("뒤로") } },
                actions = { TextButton(onClick = onAdd) { Text("새 회의") } },
            )
        },
    ) { padding ->
        Column(Modifier.padding(padding).padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            when {
                state.loading && state.meetings.isEmpty() -> CircularProgressIndicator()
                state.meetings.isEmpty() -> Text("아직 회의 기록이 없습니다. 위의 \"새 회의\"를 눌러 쓰세요.")
                else -> LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    items(state.meetings, key = { it.id }) { m -> MeetingRow(m, state.attendeeNames(m), onOpen) }
                }
            }
        }
    }
}

@Composable
private fun MeetingRow(m: Meeting, attendees: String, onOpen: (String) -> Unit) {
    Card(Modifier.fillMaxWidth().clickable { onOpen(m.id) }) {
        Column(Modifier.padding(12.dp)) {
            Text(m.title, style = MaterialTheme.typography.titleMedium)
            Text(m.whenText(), style = MaterialTheme.typography.bodySmall)
            if (attendees.isNotEmpty()) Text("참석자: $attendees", style = MaterialTheme.typography.bodySmall)
        }
    }
}

/** 명함 상세 화면 안에 넣는 "이 사람과 한 회의" 목록. */
@Composable
fun CardMeetingsSection(viewModel: MeetingListViewModel, onOpen: (String) -> Unit, onAdd: () -> Unit) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { viewModel.refresh() }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        HorizontalDivider()
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("이 사람과 한 회의", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
            TextButton(onClick = onAdd) { Text("회의 기록 쓰기") }
        }
        state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        if (!state.loading && state.error == null && state.meetings.isEmpty()) Text("아직 없습니다.")
        state.meetings.forEach { m -> MeetingRow(m, state.attendeeNames(m), onOpen) }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MeetingEditScreen(
    viewModel: MeetingEditViewModel,
    onBack: () -> Unit,
    onDone: () -> Unit,
    // 저장한 회의에만 보이는 녹음 칸(회의 녹음 모듈이 채운다). 요약 칸의 지금 내용과 바꾸는 함수를 넘긴다
    recordingSection: (@Composable (meetingId: String, currentSummary: String, setSummary: (String) -> Unit) -> Unit)? = null,
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val context = LocalContext.current
    var confirmDelete by rememberSaveable { mutableStateOf(false) }
    var pickAttendees by rememberSaveable { mutableStateOf(false) }
    var confirmLeave by rememberSaveable { mutableStateOf(false) }
    var showShare by rememberSaveable { mutableStateOf(false) }

    // 고친 내용이 있으면 [뒤로](위쪽 버튼, 시스템 뒤로 모두)에서 먼저 묻는다.
    // 저장 중에는 뒤로를 막는다(저장은 계속 진행되므로 "저장되지 않는다"고 물을 수 없다). 끝난 뒤 다시 판단한다
    fun leave() = if (state.hasUnsavedChanges) confirmLeave = true else onBack()
    BackHandler(enabled = state.saving || state.hasUnsavedChanges) { if (!state.saving) confirmLeave = true }

    fun hasCalendarPermission() =
        CALENDAR_PERMISSIONS.all { context.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }

    val permissionLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        // 결과 맵 대신 실제 권한 상태를 다시 확인한다(요청을 취소하면 빈 결과가 올 수 있음)
        if (hasCalendarPermission()) {
            viewModel.setWriteCalendar(true)
        } else {
            viewModel.calendarPermissionDenied(blocked = isPermissionBlocked(context, CALENDAR_PERMISSIONS.toList()))
        }
    }

    LaunchedEffect(state.deleted) { if (state.deleted && state.deleteMessage == null) onDone() }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(if (state.isNew) "새 회의 기록" else "회의 기록") },
                navigationIcon = { TextButton(onClick = ::leave, enabled = !state.saving) { Text("뒤로") } },
                actions = {
                    if (!state.isNew) {
                        TextButton(onClick = { showShare = true }, enabled = state.existing != null) { Text("공유") }
                        TextButton(onClick = { confirmDelete = true }, enabled = !state.saving) { Text("삭제") }
                    }
                    TextButton(onClick = viewModel::save, enabled = state.canSave) { Text("저장") }
                },
            )
        },
    ) { padding ->
        Column(
            Modifier.padding(padding).padding(16.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            if (state.loading) CircularProgressIndicator()
            if (state.notLoaded && !state.loading) {
                // 불러오지 못한 채 저장하면 새 회의가 생기므로 저장 대신 다시 불러오기를 안내한다
                Text("회의 기록을 불러오지 못해 저장할 수 없습니다.")
                OutlinedButton(onClick = viewModel::load) { Text("다시 불러오기") }
            }
            if (state.stale && !state.loading) {
                // 이 화면에서 바꾼 칸은 그대로 두고 나머지만 최신 내용으로 바꾼다
                Text("이 화면에서 고친 내용은 남기고, 고치지 않은 칸만 최신 내용으로 바꿉니다.")
                OutlinedButton(onClick = viewModel::reloadLatest) { Text("최신 내용 불러오기") }
            }

            // 1. 참석자
            Text("참석자", style = MaterialTheme.typography.titleMedium)
            val chosen = state.cards.filter { it.id in state.attendeeIds }
            Text(if (chosen.isEmpty()) "아직 고르지 않았습니다" else chosen.joinToString(", ") { it.fields.nameWithCompany })
            state.problem("attendee_ids")?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            OutlinedButton(onClick = { pickAttendees = true }, enabled = state.cards.isNotEmpty()) { Text("명함에서 참석자 고르기") }
            if (state.noCards) Text("참석자를 고르려면 먼저 명함을 추가해 주세요.", style = MaterialTheme.typography.bodySmall)

            // 2. 제목, 시간, 내용
            OutlinedTextField(
                value = state.title,
                onValueChange = viewModel::changeTitle,
                label = { Text("제목") },
                isError = state.problem("title") != null,
                supportingText = state.problem("title")?.let { { Text(it) } },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                OutlinedButton(onClick = {
                    DatePickerDialog(context, { _, y, m, d -> viewModel.changeDate(java.time.LocalDate.of(y, m + 1, d)) },
                        state.date.year, state.date.monthValue - 1, state.date.dayOfMonth).show()
                }) { Text(DATE.format(state.date)) }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                OutlinedButton(onClick = {
                    TimePickerDialog(context, { _, h, min -> viewModel.changeStart(java.time.LocalTime.of(h, min)) },
                        state.startTime.hour, state.startTime.minute, true).show()
                }) { Text("시작 " + TIME.format(state.startTime)) }
                Text("–")
                OutlinedButton(onClick = {
                    TimePickerDialog(context, { _, h, min -> viewModel.changeEnd(java.time.LocalTime.of(h, min)) },
                        state.endTime.hour, state.endTime.minute, true).show()
                }) { Text("끝 " + when (state.endDayOffset) { 0L -> ""; 1L -> "다음 날 "; else -> "${state.endDayOffset}일 뒤 " } + TIME.format(state.endTime)) }
            }
            state.problem("ends_at")?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            OutlinedTextField(
                value = state.body,
                onValueChange = viewModel::changeBody,
                label = { Text("회의 내용") },
                isError = state.problem("body") != null,
                supportingText = state.problem("body")?.let { { Text(it) } },
                minLines = 4,
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = state.summary,
                onValueChange = viewModel::changeSummary,
                label = { Text("요약 (선택)") },
                isError = state.problem("summary") != null,
                supportingText = state.problem("summary")?.let { { Text(it) } },
                minLines = 2,
                modifier = Modifier.fillMaxWidth(),
            )
            state.existing?.let { meeting -> recordingSection?.invoke(meeting.id, state.summary, viewModel::changeSummary) }

            // 3. 캘린더
            CalendarSection(state, viewModel, onTurnOn = {
                if (hasCalendarPermission()) viewModel.setWriteCalendar(true) else permissionLauncher.launch(CALENDAR_PERMISSIONS)
            })
            Button(onClick = viewModel::save, enabled = !state.saving && !state.loading, modifier = Modifier.fillMaxWidth()) {
                Text(if (state.saving) "저장 중…" else "저장")
            }
        }
    }

    if (pickAttendees) {
        AlertDialog(
            onDismissRequest = { pickAttendees = false },
            title = { Text("참석자 고르기") },
            text = {
                LazyColumn {
                    items(state.cards, key = { it.id }) { card ->
                        Row(
                            Modifier.fillMaxWidth().clickable { viewModel.toggleAttendee(card.id) },
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Checkbox(checked = card.id in state.attendeeIds, onCheckedChange = { viewModel.toggleAttendee(card.id) })
                            Column {
                                Text(card.fields.displayName)
                                val sub = listOf(card.fields.company, card.fields.title).filter { it.isNotBlank() }.joinToString(" · ")
                                if (sub.isNotEmpty()) Text(sub, style = MaterialTheme.typography.bodySmall)
                            }
                        }
                    }
                }
            },
            confirmButton = { TextButton(onClick = { pickAttendees = false }) { Text("완료") } },
        )
    }

    if (confirmLeave) {
        LeaveWithoutSavingDialog(
            onLeave = { confirmLeave = false; onBack() },
            onStay = { confirmLeave = false },
        )
    }

    val shared = state.existing
    if (showShare && shared != null) {
        // 저장한 내용을 보낸다. 고치는 중인 내용은 저장한 뒤 보낼 수 있다
        val names = shared.attendeeIds.mapNotNull { id -> state.cards.firstOrNull { it.id == id }?.fields?.displayName }
        MeetingShareDialog(
            hasSummary = shared.summary.isNotBlank(),
            hasBody = shared.body.isNotBlank(),
            unsaved = state.hasUnsavedChanges,
            onDismiss = { showShare = false },
            onShare = { includeSummary, includeBody ->
                showShare = false
                val text = meetingShareText(shared, names, includeSummary, includeBody)
                if (!shareText(context, text, "회의 기록 보내기")) viewModel.shareFailed()
            },
        )
    }

    if (confirmDelete) {
        AlertDialog(
            onDismissRequest = { confirmDelete = false },
            title = { Text("회의 기록 삭제") },
            text = {
                Text(
                    if (state.link != null) "이 회의 기록과, 이 폰에서 캘린더에 쓴 일정을 함께 지울까요? 되돌릴 수 없습니다."
                    else "이 회의 기록을 지울까요? 되돌릴 수 없습니다.",
                )
            },
            confirmButton = { TextButton(onClick = { confirmDelete = false; viewModel.delete() }) { Text("삭제") } },
            dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("취소") } },
        )
    }

    state.deleteMessage?.let { message ->
        AlertDialog(
            onDismissRequest = onDone,
            title = { Text("삭제") },
            text = { Text(message) },
            confirmButton = { TextButton(onClick = onDone) { Text("확인") } },
        )
    }

    // 결과 두 줄: 앱 저장, 캘린더 쓰기 각각
    state.result?.let { result ->
        val failed = result.calendar is CalendarOutcome.Failed
        AlertDialog(
            onDismissRequest = { viewModel.resultShown() },
            title = { Text("저장 결과") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("앱에 저장: 성공")
                    Text("캘린더: " + calendarLine(result.calendar))
                }
            },
            confirmButton = {
                if (failed) {
                    TextButton(onClick = { viewModel.resultShown(); viewModel.retryCalendar() }) { Text("캘린더만 다시 쓰기") }
                } else {
                    TextButton(onClick = { viewModel.resultShown(); if (state.hasUnsavedChanges) confirmLeave = true else onDone() }) { Text("확인") }
                }
            },
            dismissButton = if (failed) {
                { TextButton(onClick = { viewModel.resultShown(); if (state.hasUnsavedChanges) confirmLeave = true else onDone() }) { Text("나중에") } }
            } else {
                null
            },
        )
    }
}

private fun calendarLine(outcome: CalendarOutcome): String = when (outcome) {
    CalendarOutcome.NotRequested -> "쓰지 않음"
    is CalendarOutcome.Written ->
        "「${outcome.calendarName}」에 썼습니다" + if (outcome.phoneOnly) " (이 폰에만 저장됨)" else ""
    CalendarOutcome.Updated -> "일정도 고쳤습니다"
    CalendarOutcome.EventMissing -> "캘린더 앱에서 일정을 지워 고치지 않았습니다. 다시 쓰려면 \"캘린더에도 쓰기\"를 켜고 저장하세요"
    is CalendarOutcome.Failed -> "실패 (${outcome.reason})"
}

@Composable
private fun CalendarSection(state: MeetingEditState, viewModel: MeetingEditViewModel, onTurnOn: () -> Unit) {
    HorizontalDivider()
    val link = state.link
    if (link != null) {
        // 이미 이 폰의 캘린더에 쓴 회의. 저장하면 일정도 함께 고친다
        Text("이 폰의 캘린더에 쓴 일정이 있습니다. 저장하면 일정도 함께 고칩니다.", style = MaterialTheme.typography.bodySmall)
        return
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text("캘린더에도 쓰기", modifier = Modifier.weight(1f))
        Switch(checked = state.writeCalendar, onCheckedChange = { on -> if (on) onTurnOn() else viewModel.setWriteCalendar(false) })
    }
    state.calendarError?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
    if (state.calendarBlocked) {
        val context = LocalContext.current
        TextButton(onClick = { openAppSettings(context) }) { Text("설정 열기") }
    }
    if (!state.writeCalendar) return
    val calendars = state.calendars
    if (calendars == null) {
        CircularProgressIndicator()
        return
    }
    calendars.forEach { cal ->
        Row(
            Modifier.fillMaxWidth().clickable { viewModel.chooseCalendar(cal.id) },
            verticalAlignment = Alignment.CenterVertically,
        ) {
            RadioButton(selected = cal.id == state.calendarId, onClick = { viewModel.chooseCalendar(cal.id) })
            Column {
                Text(cal.label)
                Text(
                    listOfNotNull(cal.accountLabel.ifBlank { null }, if (cal.phoneOnly) "이 폰에만 저장됨" else null).joinToString(" · "),
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        }
    }
    Text("캘린더에는 제목과 참석자 이름만 넣습니다. 회의 내용은 넣지 않습니다.", style = MaterialTheme.typography.bodySmall)
    if (state.summary.isNotBlank()) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.clickable { viewModel.setIncludeSummary(!state.includeSummary) }) {
            Checkbox(checked = state.includeSummary, onCheckedChange = viewModel::setIncludeSummary)
            Text("요약도 넣기")
        }
    }
}

/** 회의 기록을 보낼 때 요약과 회의 내용을 넣을지 고르는 창. 회의 내용은 직접 쓴 기록이라 기본으로 넣지 않는다. */
@Composable
private fun MeetingShareDialog(
    hasSummary: Boolean,
    hasBody: Boolean,
    unsaved: Boolean,
    onDismiss: () -> Unit,
    onShare: (includeSummary: Boolean, includeBody: Boolean) -> Unit,
) {
    var includeSummary by rememberSaveable { mutableStateOf(true) }
    var includeBody by rememberSaveable { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("회의 기록 보내기") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("제목, 일시, 참석자 이름은 늘 넣습니다.")
                if (hasSummary) {
                    Row(Modifier.clickable { includeSummary = !includeSummary }, verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(checked = includeSummary, onCheckedChange = { includeSummary = it })
                        Text("요약 넣기")
                    }
                }
                if (hasBody) {
                    Row(Modifier.clickable { includeBody = !includeBody }, verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(checked = includeBody, onCheckedChange = { includeBody = it })
                        Text("회의 내용 넣기")
                    }
                }
                if (unsaved) {
                    Text("저장하지 않은 고친 내용은 빠집니다. 먼저 저장하면 함께 보낼 수 있습니다.", color = MaterialTheme.colorScheme.error)
                }
            }
        },
        confirmButton = { TextButton(onClick = { onShare(hasSummary && includeSummary, hasBody && includeBody) }) { Text("보내기") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
    )
}
