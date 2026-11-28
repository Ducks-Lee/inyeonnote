package dev.namecard.app.relations.ui

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Checkbox
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dev.namecard.app.relations.domain.ContactChannel
import dev.namecard.app.relations.domain.ContactSource
import dev.namecard.app.relations.domain.NotifySetting
import dev.namecard.app.relations.domain.PersonSetting
import dev.namecard.app.relations.domain.RelationGroup
import dev.namecard.app.relations.domain.SNOOZE_DAYS
import dev.namecard.app.relations.domain.SettingChange
import dev.namecard.app.relations.domain.countsText
import dev.namecard.app.relations.domain.groupLabel
import dev.namecard.app.relations.domain.orderedGroups
import dev.namecard.app.relations.domain.parseInterval
import java.time.LocalDate
import java.time.format.DateTimeParseException

// 화면 계층: 명함 화면 아래 "인맥 관리" 칸. 명함 기능은 이 칸을 모르고, 조립(MainActivity)이 붙인다.

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun CardRelationSection(viewModel: CardRelationViewModel) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val context = LocalContext.current
    LaunchedEffect(Unit) { viewModel.refresh() }

    // 버튼으로 연 앱(전화·문자·이메일). 돌아오면 연락으로 기록한다. 화면이 다시 만들어져도 잊지 않게 저장한다
    var opened by rememberSaveable { mutableStateOf<String?>(null) }
    var openError by remember { mutableStateOf<String?>(null) }
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) {
        opened?.let { wire ->
            opened = null
            viewModel.logContact(ContactChannel.of(wire), ContactSource.BUTTON)
        }
    }
    var pickGroups by rememberSaveable { mutableStateOf(false) }
    var manual by rememberSaveable { mutableStateOf(false) }
    var editSetting by rememberSaveable { mutableStateOf(false) }

    fun open(channel: ContactChannel, intent: Intent) {
        if (startSafely(context, intent)) {
            opened = channel.wire
            openError = null
        } else {
            openError = "${channel.label} 앱을 열지 못했습니다."
        }
    }

    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        HorizontalDivider()
        Text("인맥 관리", style = MaterialTheme.typography.titleMedium)
        state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        val fields = state.fields
        val relation = state.relation

        // 연락 버튼. 다른 앱에서 돌아오면 연락으로 기록한다
        if (fields != null) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                val phone = fields.phones.map { it.trim() }.firstOrNull { it.isNotEmpty() }
                if (phone != null) {
                    OutlinedButton(onClick = { open(ContactChannel.CALL, Intent(Intent.ACTION_DIAL, Uri.parse("tel:$phone"))) }) {
                        Text("전화")
                    }
                    OutlinedButton(onClick = { open(ContactChannel.SMS, Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:$phone"))) }) {
                        Text("문자")
                    }
                }
                if (fields.email.isNotBlank()) {
                    OutlinedButton(
                        onClick = { open(ContactChannel.EMAIL, Intent(Intent.ACTION_SENDTO, Uri.parse("mailto:${fields.email.trim()}"))) },
                    ) { Text("이메일") }
                }
                OutlinedButton(onClick = { manual = true }, enabled = !state.busy) { Text("연락함") }
            }
        }
        openError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        state.justLogged?.let { logged ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("${logged.channel.label} 연락을 기록했습니다.", Modifier.weight(1f))
                TextButton(onClick = viewModel::cancelLogged, enabled = !state.busy) { Text("취소") }
                TextButton(onClick = viewModel::loggedShown) { Text("닫기") }
            }
        }
        state.message?.let {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(it, Modifier.weight(1f))
                TextButton(onClick = viewModel::messageShown) { Text("닫기") }
            }
        }

        if (relation != null) {
            // 관계 분류
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("관계 분류", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
                TextButton(onClick = { pickGroups = true }, enabled = !state.busy && state.groups.isNotEmpty()) { Text("고르기") }
            }
            val byId = state.groupById
            val labels = relation.groupIds.mapNotNull { id -> byId[id]?.let { groupLabel(it, byId) } }
            if (labels.isEmpty()) {
                Text("붙인 분류가 없습니다.")
            } else {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    labels.forEach { AssistChip(onClick = { pickGroups = true }, label = { Text(it) }) }
                }
            }

            // 연락 숫자
            val s = relation.stats
            Text("연락 기록", style = MaterialTheme.typography.titleSmall)
            Text("마지막 연락: ${s.lastContactOn?.toString() ?: "기록 없음"}")
            Text("회의: ${s.meetingCount}번")
            Text("최근 3개월: ${countsText(s.contacts3m)}")
            Text("최근 12개월: ${countsText(s.contacts12m)}")
            if (s.noticeCount > 0) Text("공지: ${s.noticeCount}번 (마지막 연락일에는 넣지 않습니다)")
            Text(
                "앱에 기록된 연락만 셉니다. 통화나 문자를 앱 밖에서 했으면 [연락함]으로 남겨 주세요.",
                style = MaterialTheme.typography.bodySmall,
            )
            relation.recentLogs.forEach { log ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("${log.contactedOn} · ${log.channel.label}", Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
                    if (log.channel != ContactChannel.NOTICE) {
                        TextButton(onClick = { viewModel.deleteLog(log.id) }, enabled = !state.busy) { Text("지우기") }
                    }
                }
            }

            // 사람별 알림 설정
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("알림: ${settingSummary(relation.setting)}", Modifier.weight(1f))
                TextButton(onClick = { editSetting = true }, enabled = !state.busy) { Text("바꾸기") }
            }
        }
    }

    val relation = state.relation
    if (pickGroups && relation != null) {
        GroupPickerDialog(
            groups = state.groups,
            selected = relation.groupIds.toSet(),
            onDismiss = { pickGroups = false },
            onSave = { pickGroups = false; viewModel.setGroups(it) },
        )
    }
    if (manual) {
        ManualContactDialog(
            onDismiss = { manual = false },
            onSave = { channel, on -> manual = false; viewModel.logContact(channel, ContactSource.MANUAL, on) },
        )
    }
    if (editSetting && relation != null) {
        PersonSettingDialog(
            setting = relation.setting,
            onDismiss = { editSetting = false },
            onSave = { editSetting = false; viewModel.updateSetting(it) },
        )
    }
}

private fun startSafely(context: Context, intent: Intent): Boolean = try {
    context.startActivity(intent)
    true
} catch (_: ActivityNotFoundException) {
    false
} catch (_: SecurityException) {
    false
}

private fun settingSummary(s: PersonSetting): String {
    val parts = mutableListOf<String>()
    parts += when (s.notify) {
        NotifySetting.FOLLOW -> "분류·기본값을 따름"
        NotifySetting.ON -> "켬"
        NotifySetting.OFF -> "끔"
    }
    s.intervalDays?.let { parts += "${it}일마다" }
    s.snoozeUntil?.let { parts += "${it}까지 쉼" }
    return parts.joinToString(", ")
}

/** 명함에 붙일 분류 고르기. 큰 분류와 세부 분류를 함께 보여 준다. */
@Composable
fun GroupPickerDialog(
    groups: List<RelationGroup>,
    selected: Set<String>,
    onDismiss: () -> Unit,
    onSave: (List<String>) -> Unit,
    title: String = "관계 분류 고르기",
    confirmLabel: String = "저장",
) {
    var picked by remember { mutableStateOf(selected) }
    val ordered = remember(groups) { orderedGroups(groups) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            Column(Modifier.heightIn(max = 420.dp).verticalScroll(rememberScrollState())) {
                ordered.forEach { g ->
                    val checked = g.id in picked
                    Row(
                        Modifier.fillMaxWidth().clickable { picked = if (checked) picked - g.id else picked + g.id }
                            .padding(start = if (g.parentId == null) 0.dp else 24.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Checkbox(checked = checked, onCheckedChange = { picked = if (checked) picked - g.id else picked + g.id })
                        Text(g.name)
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = { onSave(ordered.map { it.id }.filter { it in picked }) }) { Text(confirmLabel) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
    )
}

/** [연락함]: 수단과 날짜를 골라 직접 남긴다. */
@Composable
private fun ManualContactDialog(onDismiss: () -> Unit, onSave: (ContactChannel, LocalDate) -> Unit) {
    var channel by rememberSaveable { mutableStateOf(ContactChannel.CALL.wire) }
    var dateText by rememberSaveable { mutableStateOf(LocalDate.now().toString()) }
    var problem by remember { mutableStateOf<String?>(null) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("연락 기록 남기기") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                ContactChannel.manual.forEach { c ->
                    Row(
                        Modifier.fillMaxWidth().selectable(selected = channel == c.wire, onClick = { channel = c.wire }),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        RadioButton(selected = channel == c.wire, onClick = { channel = c.wire })
                        Text(c.label)
                    }
                }
                OutlinedTextField(
                    value = dateText,
                    onValueChange = { dateText = it; problem = null },
                    label = { Text("날짜 (예: 2026-12-01)") },
                    singleLine = true,
                    isError = problem != null,
                    supportingText = problem?.let { { Text(it) } },
                )
            }
        },
        confirmButton = {
            TextButton(onClick = {
                val day = try {
                    LocalDate.parse(dateText.trim())
                } catch (_: DateTimeParseException) {
                    null
                }
                when {
                    day == null -> problem = "날짜를 2026-12-01 모양으로 입력해 주세요"
                    day.isAfter(LocalDate.now()) -> problem = "앞으로의 날짜에는 기록할 수 없습니다"
                    else -> onSave(ContactChannel.of(channel), day)
                }
            }) { Text("기록") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
    )
}

/** 사람별 알림 설정: 기간(빈 칸이면 따름), 켜짐(따름·켬·끔), 쉬는 기간 풀기·주기. */
@Composable
private fun PersonSettingDialog(setting: PersonSetting, onDismiss: () -> Unit, onSave: (SettingChange) -> Unit) {
    var intervalText by rememberSaveable { mutableStateOf(setting.intervalDays?.toString().orEmpty()) }
    var notify by rememberSaveable { mutableStateOf(setting.notify.wire) }
    var snooze by rememberSaveable { mutableStateOf(setting.snoozeUntil?.toString()) }
    var problem by remember { mutableStateOf<String?>(null) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("이 사람의 알림") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                OutlinedTextField(
                    value = intervalText,
                    onValueChange = { intervalText = it; problem = null },
                    label = { Text("며칠마다 알릴지 (비우면 분류·기본값)") },
                    singleLine = true,
                    isError = problem != null,
                    supportingText = problem?.let { { Text(it) } },
                )
                NotifySetting.entries.forEach { n ->
                    Row(
                        Modifier.fillMaxWidth().selectable(selected = notify == n.wire, onClick = { notify = n.wire }),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        RadioButton(selected = notify == n.wire, onClick = { notify = n.wire })
                        Text(
                            when (n) {
                                NotifySetting.FOLLOW -> "따름 (분류와 기본 설정대로)"
                                NotifySetting.ON -> "켬 (분류가 꺼져 있어도 알림)"
                                NotifySetting.OFF -> "끔"
                            },
                        )
                    }
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(snooze?.let { "${it}까지 알리지 않음" } ?: "쉬는 기간 없음", Modifier.weight(1f))
                    if (snooze != null) {
                        TextButton(onClick = { snooze = null }) { Text("풀기") }
                    } else {
                        TextButton(onClick = { snooze = LocalDate.now().plusDays(SNOOZE_DAYS).toString() }) { Text("1주 쉬기") }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = {
                val parsed = parseInterval(intervalText)
                val interval = parsed.getOrElse { problem = it.message; return@TextButton }
                val snoozeDay = snooze?.let(LocalDate::parse)
                onSave(
                    SettingChange(
                        intervalDays = interval,
                        clearInterval = interval == null,
                        notify = NotifySetting.of(notify),
                        snoozeUntil = snoozeDay,
                        clearSnooze = snoozeDay == null,
                    ),
                )
            }) { Text("저장") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
    )
}
