package dev.namecard.app.relations.ui

import dev.namecard.app.shared.openAppSettings
import dev.namecard.app.shared.isPermissionBlocked
import dev.namecard.app.shared.ui.InitialAvatar
import android.content.pm.PackageManager
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.Lifecycle
import android.Manifest
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.material3.AlertDialog
import dev.namecard.app.shared.ui.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TimePicker
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.rememberTimePickerState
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
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dev.namecard.app.shared.withObjectParticle
import dev.namecard.app.relations.data.canNotify
import dev.namecard.app.relations.domain.ContactChannel
import dev.namecard.app.relations.domain.GroupChange
import dev.namecard.app.relations.domain.NotifySetting
import dev.namecard.app.relations.domain.OverduePerson
import dev.namecard.app.relations.domain.RelationGroup
import dev.namecard.app.relations.domain.ReminderState
import dev.namecard.app.relations.domain.groupLabel
import dev.namecard.app.relations.domain.orderedGroups
import dev.namecard.app.relations.domain.parseInterval
import java.time.LocalTime

// 화면 계층: 인맥 관리 설정 화면, "오래 연락 안 한 사람" 화면, 명함 목록 위의 분류 거르기 줄.

/** 분류를 고치는 창에서 무엇을 하는지. */
private sealed interface GroupEdit {
    data class AddTop(val dummy: Int = 0) : GroupEdit
    data class AddSub(val parent: RelationGroup) : GroupEdit
    data class Change(val group: RelationGroup) : GroupEdit
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
// onBack이 없으면(아래쪽 [인맥] 탭의 첫 화면) 뒤로 버튼을 두지 않는다. onNotice가 있으면 [공지] 입구를 둔다
fun RelationHomeScreen(
    viewModel: RelationHomeViewModel,
    onBack: (() -> Unit)?,
    onOverdue: () -> Unit,
    onNotice: (() -> Unit)? = null,
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val context = LocalContext.current
    val snackbar = remember { SnackbarHostState() }
    LaunchedEffect(Unit) { viewModel.refresh() }
    LaunchedEffect(state.message) {
        state.message?.let {
            snackbar.showSnackbar(it)
            viewModel.messageShown()
        }
    }
    // 알림을 켤 때 알림 권한을 묻는다(안드로이드 13부터). 거절해도 켜 두고 안내한다(목록 화면은 쓸 수 있다)
    // 알림을 켜 둔 채 권한이 없으면 안내를 계속 보인다. 폰 설정에서 바꾸고 돌아오면 다시 확인한다
    var notifyAllowed by remember { mutableStateOf(canNotify(context)) }
    var notifyBlocked by remember { mutableStateOf(false) }
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { notifyAllowed = canNotify(context) }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        viewModel.setEnabled(true)
        notifyAllowed = canNotify(context)
        if (!granted) {
            notifyBlocked = isPermissionBlocked(context, listOf(Manifest.permission.POST_NOTIFICATIONS))
            viewModel.notificationDenied()
        }
    }
    var edit by remember { mutableStateOf<GroupEdit?>(null) }
    var pickTime by rememberSaveable { mutableStateOf(false) }
    var deleteTarget by remember { mutableStateOf<RelationGroup?>(null) }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("인맥 관리") },
                navigationIcon = { if (onBack != null) TextButton(onClick = onBack) { Text("뒤로") } },
                actions = {
                    TextButton(onClick = onOverdue) { Text("연락할 사람") }
                    if (onNotice != null) TextButton(onClick = onNotice) { Text("공지") }
                },
            )
        },
        snackbarHost = { SnackbarHost(snackbar) },
    ) { padding ->
        val digest = state.digest
        LazyColumn(
            Modifier.padding(padding),
            contentPadding = PaddingValues(16.dp, 8.dp, 16.dp, 32.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            state.error?.let { error ->
                item {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("불러오지 못했습니다: $error", color = MaterialTheme.colorScheme.error)
                        Button(onClick = viewModel::refresh) { Text("다시 시도") }
                    }
                }
            }
            if (digest == null) {
                if (state.loading) item { CircularProgressIndicator() }
                return@LazyColumn
            }
            val prefs = digest.preferences
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("연락 알림", style = MaterialTheme.typography.titleMedium)
                        Text("오래 연락하지 않은 사람을 하루 한 번 알려 줍니다.", style = MaterialTheme.typography.bodySmall)
                    }
                    Switch(
                        checked = prefs.enabled,
                        enabled = !state.busy,
                        onCheckedChange = { on ->
                            if (on && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !canNotify(context)) {
                                permission.launch(Manifest.permission.POST_NOTIFICATIONS)
                            } else {
                                viewModel.setEnabled(on)
                            }
                        },
                    )
                }
            }
            if (prefs.enabled && !notifyAllowed) {
                item {
                    Column {
                        Text(
                            "알림 권한이 꺼져 있어 연락 알림이 오지 않습니다. 오래 연락하지 않은 사람은 [연락할 사람]에서 볼 수 있습니다.",
                            color = MaterialTheme.colorScheme.error,
                            style = MaterialTheme.typography.bodySmall,
                        )
                        Row {
                            val canAsk = Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !notifyBlocked &&
                                context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                            if (canAsk) {
                                TextButton(onClick = { permission.launch(Manifest.permission.POST_NOTIFICATIONS) }) { Text("권한 요청") }
                            }
                            TextButton(onClick = { openAppSettings(context) }) { Text("설정 열기") }
                        }
                    }
                }
            }
            item { IntervalRow("기본 기간(일)", prefs.defaultIntervalDays, enabled = !state.busy, onSave = viewModel::setDefaultInterval) }
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("알림 시각: ${state.reminderTime}", Modifier.weight(1f))
                    TextButton(onClick = { pickTime = true }) { Text("바꾸기") }
                }
            }
            item {
                Text(
                    "기간 규칙: 사람별 기간 → 켜진 분류의 기간 중 가장 짧은 것 → 기본 기간. " +
                        "기준일은 마지막 연락일, 알림을 켠 날, 명함 등록일 중 가장 늦은 날입니다.",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            item { HorizontalDivider() }
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("관계 분류", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                    TextButton(onClick = { edit = GroupEdit.AddTop() }, enabled = !state.busy) { Text("큰 분류 추가") }
                }
            }
            val byId = digest.groups.associateBy { it.id }
            items(orderedGroups(digest.groups), key = { it.id }) { g ->
                Row(
                    Modifier.fillMaxWidth().padding(start = if (g.parentId == null) 0.dp else 24.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(Modifier.weight(1f)) {
                        Text(g.name, style = if (g.parentId == null) MaterialTheme.typography.titleSmall else MaterialTheme.typography.bodyLarge)
                        Text(groupSummary(g, byId, state.cardCount(g.id)), style = MaterialTheme.typography.bodySmall)
                    }
                    if (g.parentId == null) {
                        TextButton(onClick = { edit = GroupEdit.AddSub(g) }, enabled = !state.busy) { Text("세부 추가") }
                    }
                    TextButton(onClick = { edit = GroupEdit.Change(g) }, enabled = !state.busy) { Text("고치기") }
                }
            }
        }
    }

    edit?.let { e ->
        GroupEditDialog(
            edit = e,
            onDismiss = { edit = null },
            onAdd = { name, parent -> viewModel.addGroup(name, parent).also { if (it == null) edit = null } },
            onChange = { g, name, change ->
                viewModel.changeGroup(g.id, name.takeIf { it.trim() != g.name }, change).also { if (it == null) edit = null }
            },
            onDelete = { g -> edit = null; deleteTarget = g },
        )
    }
    deleteTarget?.let { g ->
        val losing = state.losing(g.id)
        val subs = state.groups.count { it.parentId == g.id }
        AlertDialog(
            onDismissRequest = { deleteTarget = null },
            title = { Text("\"${g.name}\" 분류 지우기") },
            text = {
                Text(
                    buildString {
                        if (subs > 0) append("세부 분류 ${subs}개도 함께 지워집니다.\n")
                        append(if (losing > 0) "명함 ${losing}장에서 이 분류가 빠집니다. 명함은 지워지지 않습니다." else "이 분류가 붙은 명함은 없습니다.")
                    },
                )
            },
            confirmButton = { TextButton(onClick = { deleteTarget = null; viewModel.deleteGroup(g.id) }) { Text("지우기") } },
            dismissButton = { TextButton(onClick = { deleteTarget = null }) { Text("취소") } },
        )
    }
    if (pickTime) {
        val picker = rememberTimePickerState(state.reminderTime.hour, state.reminderTime.minute, is24Hour = false)
        AlertDialog(
            onDismissRequest = { pickTime = false },
            title = { Text("알림 시각") },
            text = { TimePicker(state = picker) },
            confirmButton = {
                TextButton(onClick = { pickTime = false; viewModel.setReminderTime(LocalTime.of(picker.hour, picker.minute)) }) { Text("저장") }
            },
            dismissButton = { TextButton(onClick = { pickTime = false }) { Text("취소") } },
        )
    }
}

private fun groupSummary(g: RelationGroup, byId: Map<String, RelationGroup>, cards: Int): String {
    val parts = mutableListOf("명함 ${cards}장")
    parts += when (g.notify) {
        NotifySetting.FOLLOW -> if (g.parentId == null) "알림 기본값" else "알림은 ${withObjectParticle(byId[g.parentId]?.name ?: "큰 분류")} 따름"
        NotifySetting.ON -> "알림 켬"
        NotifySetting.OFF -> "알림 끔"
    }
    g.intervalDays?.let { parts += "${it}일마다" }
    return parts.joinToString(" · ")
}

@Composable
private fun IntervalRow(label: String, current: Int, enabled: Boolean, onSave: (Int) -> Unit) {
    var text by rememberSaveable(current) { mutableStateOf(current.toString()) }
    var problem by remember { mutableStateOf<String?>(null) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        OutlinedTextField(
            value = text,
            onValueChange = { text = it; problem = null },
            label = { Text(label) },
            singleLine = true,
            isError = problem != null,
            supportingText = problem?.let { { Text(it) } },
            modifier = Modifier.weight(1f),
        )
        TextButton(
            enabled = enabled && text.trim() != current.toString(),
            onClick = {
                val days = parseInterval(text).getOrElse { problem = it.message; return@TextButton }
                if (days == null) problem = "기본 기간은 비울 수 없습니다" else onSave(days)
            },
        ) { Text("저장") }
    }
}

@Composable
private fun GroupEditDialog(
    edit: GroupEdit,
    onDismiss: () -> Unit,
    onAdd: (String, String?) -> String?,
    onChange: (RelationGroup, String, GroupChange) -> String?,
    onDelete: (RelationGroup) -> Unit,
) {
    val group = (edit as? GroupEdit.Change)?.group
    var name by rememberSaveable { mutableStateOf(group?.name.orEmpty()) }
    var intervalText by rememberSaveable { mutableStateOf(group?.intervalDays?.toString().orEmpty()) }
    var notify by rememberSaveable { mutableStateOf(group?.notify?.wire ?: NotifySetting.FOLLOW.wire) }
    var problem by remember { mutableStateOf<String?>(null) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = {
            Text(
                when (edit) {
                    is GroupEdit.AddTop -> "큰 분류 추가"
                    is GroupEdit.AddSub -> "\"${edit.parent.name}\" 아래 세부 분류 추가"
                    is GroupEdit.Change -> "분류 고치기"
                },
            )
        },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it; problem = null },
                    label = { Text("이름") },
                    singleLine = true,
                    isError = problem != null,
                    supportingText = problem?.let { { Text(it) } },
                )
                if (group != null) {
                    OutlinedTextField(
                        value = intervalText,
                        onValueChange = { intervalText = it; problem = null },
                        label = { Text(if (group.parentId == null) "며칠마다 알릴지 (비우면 기본 기간)" else "며칠마다 알릴지 (비우면 큰 분류를 따름)") },
                        singleLine = true,
                    )
                    NotifySetting.entries.forEach { n ->
                        Row(
                            Modifier.fillMaxWidth().selectable(selected = notify == n.wire, onClick = { notify = n.wire }),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            RadioButton(selected = notify == n.wire, onClick = { notify = n.wire })
                            Text(
                                when (n) {
                                    NotifySetting.FOLLOW -> if (group.parentId == null) "알림 기본값(켬)" else "큰 분류를 따름"
                                    NotifySetting.ON -> "알림 켬"
                                    NotifySetting.OFF -> "알림 끔 (사람별로 켠 사람은 알림)"
                                },
                            )
                        }
                    }
                    TextButton(onClick = { onDelete(group) }) { Text("이 분류 지우기", color = MaterialTheme.colorScheme.error) }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = {
                problem = when (edit) {
                    is GroupEdit.AddTop -> onAdd(name, null)
                    is GroupEdit.AddSub -> onAdd(name, edit.parent.id)
                    is GroupEdit.Change -> {
                        val interval = parseInterval(intervalText).getOrElse { problem = it.message; return@TextButton }
                        onChange(
                            edit.group,
                            name,
                            GroupChange(intervalDays = interval, clearInterval = interval == null, notify = NotifySetting.of(notify)),
                        )
                    }
                }
            }) { Text("저장") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun OverdueScreen(viewModel: OverdueViewModel, onBack: () -> Unit, onOpenCard: (String) -> Unit, onSettings: () -> Unit) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val snackbar = remember { SnackbarHostState() }
    LaunchedEffect(Unit) { viewModel.refresh() }
    LaunchedEffect(state.message) {
        state.message?.let {
            snackbar.showSnackbar(it)
            viewModel.messageShown()
        }
    }
    var contactFor by remember { mutableStateOf<OverduePerson?>(null) }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("오래 연락 안 한 사람") },
                navigationIcon = { TextButton(onClick = onBack) { Text("뒤로") } },
                actions = { TextButton(onClick = onSettings) { Text("설정") } },
            )
        },
        snackbarHost = { SnackbarHost(snackbar) },
    ) { padding ->
        LazyColumn(
            Modifier.padding(padding),
            contentPadding = PaddingValues(16.dp, 8.dp, 16.dp, 32.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (!state.enabled && !state.loading && state.error == null) {
                item { Text("연락 알림이 꺼져 있습니다. 목록은 그대로 볼 수 있고, 설정에서 알림을 켤 수 있습니다.") }
            }
            item { Text("앱에 기록된 연락과 회의만으로 계산합니다.", style = MaterialTheme.typography.bodySmall) }
            state.error?.let { error ->
                item {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("불러오지 못했습니다: $error", color = MaterialTheme.colorScheme.error)
                        Button(onClick = viewModel::refresh) { Text("다시 시도") }
                    }
                }
            }
            if (state.loading && state.people.isEmpty()) item { CircularProgressIndicator() }
            if (!state.loading && state.error == null && state.people.isEmpty()) item { Text("기간을 넘긴 사람이 없습니다.") }
            items(state.people, key = { it.card.cardId }) { p ->
                Card(Modifier.fillMaxWidth()) {
                    // 메신저 친구 목록처럼 왼쪽에 이름 첫 글자 동그라미
                    Row(Modifier.padding(16.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                    InitialAvatar(p.card.name, p.card.company, 44.dp)
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        TextButton(onClick = { onOpenCard(p.card.cardId) }, contentPadding = PaddingValues(0.dp)) {
                            Text(
                                listOf(p.card.name.ifBlank { "이름 없는 명함" }, p.card.company).filter { it.isNotBlank() }.joinToString(" · "),
                                style = MaterialTheme.typography.titleMedium,
                            )
                        }
                        Text(
                            "마지막 연락: ${p.card.lastContactOn?.toString() ?: "기록 없음"} · ${p.intervalDays}일 기준 · ${p.daysOver}일 지남",
                            style = MaterialTheme.typography.bodySmall,
                        )
                        if (p.state != ReminderState.NOTIFY) {
                            Text(
                                p.state.label + (p.card.setting.snoozeUntil?.takeIf { p.state == ReminderState.SNOOZED }?.let { " (${it}까지)" } ?: ""),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.outline,
                            )
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            TextButton(onClick = { contactFor = p }, enabled = !state.busy) { Text("연락함") }
                            TextButton(onClick = { viewModel.snooze(p.card.cardId) }, enabled = !state.busy) { Text("1주 뒤 다시") }
                        }
                    }
                    }
                }
            }
        }
    }

    contactFor?.let { p ->
        AlertDialog(
            onDismissRequest = { contactFor = null },
            title = { Text("어떻게 연락했나요?") },
            text = {
                Column {
                    ContactChannel.manual.forEach { c ->
                        TextButton(onClick = { contactFor = null; viewModel.contacted(p.card.cardId, c) }) { Text(c.label) }
                    }
                }
            },
            confirmButton = {},
            dismissButton = { TextButton(onClick = { contactFor = null }) { Text("취소") } },
        )
    }
}

/** 명함 목록 위의 분류 거르기 줄. 분류가 없거나 불러오지 못하면 아무것도 보이지 않는다. */
@Composable
fun GroupFilterBar(viewModel: GroupFilterViewModel) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { viewModel.refresh() }
    val groups = state.groups
    if (groups.isEmpty()) return
    val byId = groups.associateBy { it.id }
    // 명함이 붙은 분류만 보인다. 고른 분류는 명함이 없어도 보인다(풀 수 있게)
    val used = state.digest?.cards.orEmpty().flatMap { it.groupIds }.toSet()
    val shown = orderedGroups(groups).filter { g -> g.id in used || g.id == state.selected || groups.any { it.parentId == g.id && it.id in used } }
    if (shown.isEmpty()) return
    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        FilterChip(selected = state.selected == null, onClick = { viewModel.select(null) }, label = { Text("전체") })
        shown.forEach { g ->
            FilterChip(
                selected = state.selected == g.id,
                onClick = { viewModel.select(if (state.selected == g.id) null else g.id) },
                label = { Text(groupLabel(g, byId)) },
            )
        }
    }
}
