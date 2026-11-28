package dev.namecard.app.cards.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dev.namecard.app.cards.domain.CardField
import dev.namecard.app.cards.domain.MAX_PHONES
import dev.namecard.app.cards.domain.MergeCandidate
import dev.namecard.app.cards.domain.MergeDraft
import dev.namecard.app.cards.domain.MergeSide
import dev.namecard.app.cards.domain.PHONES_KEY
import dev.namecard.app.cards.domain.phoneKey

// 화면 계층: 같은 사람 명함 합치기. 후보 창(상세 화면에서 띄움)과 두 명함 비교 화면.

/** 같은 사람으로 보이는 명함 후보 창. 후보를 누르면 비교 화면으로 간다. 자동으로 합치지 않는다. */
@Composable
internal fun MergeCandidatesDialog(
    candidates: List<MergeCandidate>,
    onPick: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("같은 사람의 명함인가요?") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("같은 사람으로 보이는 명함이 있습니다. 하나로 합칠 명함을 고르세요.", style = MaterialTheme.typography.bodyMedium)
                candidates.forEach { candidate ->
                    val fields = candidate.card.fields
                    Card(Modifier.fillMaxWidth().clickable { onPick(candidate.card.id) }) {
                        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(fields.displayName.ifBlank { "이름 없는 명함" }, style = MaterialTheme.typography.titleSmall)
                            val sub = listOf(fields.company, fields.title).filter { it.isNotBlank() && it != fields.displayName }
                            if (sub.isNotEmpty()) Text(sub.joinToString(" · "), style = MaterialTheme.typography.bodySmall)
                            Text(
                                candidate.reasons.joinToString(", "),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.primary,
                            )
                        }
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("따로 두기") } },
    )
}

private fun sideLabel(side: MergeSide) = if (side == MergeSide.FIRST) "지금 명함" else "고른 명함"

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CardMergeScreen(
    viewModel: CardMergeViewModel,
    onBack: () -> Unit,
    onMerged: (String) -> Unit,
    onGone: () -> Unit,
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(state.mergedCardId) { state.mergedCardId?.let(onMerged) }
    // 합치는 중에 화면을 떠나지 않게 한다. 응답을 못 받은 채 떠나면 결과를 알 수 없다
    BackHandler(enabled = state.submitting) {}

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("명함 합치기") },
                navigationIcon = { TextButton(onClick = onBack, enabled = !state.submitting) { Text("취소") } },
            )
        },
    ) { padding ->
        Column(
            Modifier.padding(padding).padding(16.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            val draft = state.draft
            if ((state.loading || state.submitting) && draft == null) CircularProgressIndicator()
            if (draft == null && state.awaitingResult) {
                // 다시 뜬 화면에서 앞서 보낸 합치기의 결과를 확인하는 중
                Text(state.message ?: "앞서 보낸 합치기의 결과를 확인하고 있습니다.", style = MaterialTheme.typography.bodyMedium)
                Button(onClick = viewModel::merge, enabled = state.canSubmit) { Text("다시 보내기") }
            } else if (draft == null) {
                state.message?.let {
                    Text("명함을 불러오지 못했습니다: $it", color = MaterialTheme.colorScheme.error)
                    Button(onClick = viewModel::load) { Text("다시 시도") }
                }
            } else {
                MergeContent(draft, state, viewModel)
            }
        }
    }

    state.goneMessage?.let { message ->
        AlertDialog(
            onDismissRequest = onGone,
            title = { Text("합칠 수 없습니다") },
            text = { Text(message) },
            confirmButton = { TextButton(onClick = onGone) { Text("명함 목록으로") } },
        )
    }
}

@Composable
private fun MergeContent(draft: MergeDraft, state: CardMergeState, viewModel: CardMergeViewModel) {
    val enabled = state.editable
    val keptSide = if (draft.newerSide == MergeSide.FIRST) MergeSide.SECOND else MergeSide.FIRST
    Text(
        "먼저 저장한 명함(${sideLabel(keptSide)})을 남기고, 다른 명함의 메모를 옮긴 뒤 지웁니다. 30일 안에 되돌릴 수 있습니다.",
        style = MaterialTheme.typography.bodyMedium,
    )
    state.warning?.let { WarningCard(it) }
    if (state.changedElsewhere) {
        Card {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(state.message ?: "", color = MaterialTheme.colorScheme.error)
                Button(onClick = viewModel::load, enabled = !state.loading) { Text("최신 내용으로 다시 비교") }
            }
        }
    }

    val differing = draft.differingFields
    if (differing.isEmpty()) {
        Text("두 명함의 글자 항목이 모두 같습니다.", style = MaterialTheme.typography.bodyMedium)
    } else {
        Text("값이 다른 칸: 남길 값을 고르세요", style = MaterialTheme.typography.titleSmall)
    }
    differing.forEach { field -> FieldChoice(field, draft, enabled, viewModel) }

    PhoneSection(draft, enabled, viewModel)

    val leftOver = draft.leftOver()
    if (leftOver.isNotEmpty()) {
        Text("고르지 않은 값은 합친 명함에 \"예전 정보\" 메모로 남습니다", style = MaterialTheme.typography.titleSmall)
        leftOver.forEach { (key, value) -> Text("· ${fieldLabel(key)}: $value", style = MaterialTheme.typography.bodyMedium) }
    }
    val moving = draft.card(draft.newerSide).notes.size
    if (moving > 0) Text("메모 ${moving}개를 남길 명함으로 옮깁니다.", style = MaterialTheme.typography.bodyMedium)

    if (!state.changedElsewhere) state.message?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    if (!state.warningChecked && !state.awaitingResult) {
        Text("이전 합치기 기록을 확인하는 중입니다.", style = MaterialTheme.typography.bodySmall)
    }
    Button(
        onClick = viewModel::merge,
        enabled = state.canSubmit,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Text(
            when {
                state.submitting -> "합치는 중"
                state.awaitingResult -> "다시 보내기"
                else -> "합치기"
            },
        )
    }
}

@Composable
private fun WarningCard(text: String) {
    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer)) {
        Text(text, Modifier.padding(12.dp), color = MaterialTheme.colorScheme.onErrorContainer)
    }
}

private fun fieldLabel(key: String): String =
    if (key == PHONES_KEY) "전화번호" else FIELD_LABELS.entries.firstOrNull { it.key.key == key }?.value ?: key

@Composable
private fun FieldChoice(field: CardField, draft: MergeDraft, enabled: Boolean, viewModel: CardMergeViewModel) {
    Column {
        Text(FIELD_LABELS.getValue(field), style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
        MergeSide.entries.forEach { side ->
            val value = draft.card(side).fields[field].trim()
            Row(
                Modifier.fillMaxWidth().selectable(
                    selected = draft.sideFor(field) == side,
                    enabled = enabled,
                    role = Role.RadioButton,
                    onClick = { viewModel.choose(field, side) },
                ),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                RadioButton(selected = draft.sideFor(field) == side, onClick = null, enabled = enabled)
                Column(Modifier.padding(start = 8.dp)) {
                    Text(value.ifEmpty { "(빈 칸)" }, style = MaterialTheme.typography.bodyLarge)
                    Text(sideLabel(side), style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}

@Composable
private fun PhoneSection(draft: MergeDraft, enabled: Boolean, viewModel: CardMergeViewModel) {
    val union = draft.unionPhones
    if (union.isEmpty()) return
    Text("전화번호", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
    if (!draft.needsPhonePick) {
        Text("두 명함의 번호를 모두 남깁니다(같은 번호는 하나만).", style = MaterialTheme.typography.bodySmall)
        union.forEach { Text(it, style = MaterialTheme.typography.bodyLarge) }
        return
    }
    val picked = draft.pickedPhones.map(::phoneKey).toSet()
    Text(
        "두 명함의 번호가 ${union.size}개라 한 명함에 넣을 수 있는 ${MAX_PHONES}개를 넘습니다. 남길 번호를 고르세요(${picked.size}/$MAX_PHONES).",
        style = MaterialTheme.typography.bodySmall,
        color = if (draft.canSubmit) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.error,
    )
    union.forEach { phone ->
        val checked = phoneKey(phone) in picked
        val canCheck = checked || picked.size < MAX_PHONES
        Row(
            Modifier.fillMaxWidth().toggleable(
                value = checked,
                enabled = enabled && canCheck,
                role = Role.Checkbox,
                onValueChange = { viewModel.togglePhone(phone) },
            ),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Checkbox(checked = checked, onCheckedChange = null, enabled = enabled && canCheck)
            Text(phone, Modifier.padding(start = 8.dp), style = MaterialTheme.typography.bodyLarge)
        }
    }
}
