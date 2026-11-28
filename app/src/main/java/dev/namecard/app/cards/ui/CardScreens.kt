package dev.namecard.app.cards.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dev.namecard.app.cards.domain.CardField
import dev.namecard.app.cards.domain.CardFields

// 화면 계층: 명함 목록, 상세, 입력·수정 화면

private val FIELD_LABELS = linkedMapOf(
    CardField.NAME to "이름",
    CardField.COMPANY to "회사",
    CardField.DEPARTMENT to "부서",
    CardField.TITLE to "직함",
    CardField.EMAIL to "이메일",
    CardField.ADDRESS to "주소",
    CardField.WEBSITE to "홈페이지",
    CardField.MEMO to "메모",
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CardListScreen(
    viewModel: CardListViewModel,
    onOpen: (String) -> Unit,
    onAdd: () -> Unit,
    onCalendarExperiment: () -> Unit,
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    // 이 화면에 들어올 때마다 다시 불러온다
    LaunchedEffect(Unit) { viewModel.refresh() }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("명함") },
                actions = { TextButton(onClick = onCalendarExperiment) { Text("캘린더 실험") } },
            )
        },
        floatingActionButton = { ExtendedFloatingActionButton(onClick = onAdd) { Text("명함 추가") } },
    ) { padding ->
        Box(Modifier.padding(padding).fillMaxSize()) {
            when {
                state.error != null && state.cards.isEmpty() -> Column(
                    Modifier.align(Alignment.Center).padding(24.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    Text("명함을 불러오지 못했습니다: ${state.error}")
                    Button(onClick = viewModel::refresh) { Text("다시 시도") }
                }
                state.loading && state.cards.isEmpty() -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                state.cards.isEmpty() -> Text(
                    "등록된 명함이 없습니다.\n아래 \"명함 추가\" 버튼으로 첫 명함을 등록하세요.",
                    Modifier.align(Alignment.Center).padding(24.dp),
                )
                else -> LazyColumn(
                    contentPadding = PaddingValues(16.dp, 8.dp, 16.dp, 96.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    // 예전 목록은 그대로 두고, 최신으로 불러오지 못했음을 위에 알린다
                    state.error?.let { error ->
                        item {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Text("최신 목록을 불러오지 못했습니다: $error", Modifier.weight(1f), color = MaterialTheme.colorScheme.error)
                                TextButton(onClick = viewModel::refresh) { Text("다시 시도") }
                            }
                        }
                    }
                    items(state.cards, key = { it.id }) { card ->
                        Card(Modifier.fillMaxWidth().clickable { onOpen(card.id) }) {
                            Column(Modifier.padding(16.dp)) {
                                Text(card.fields.displayName, style = MaterialTheme.typography.titleMedium)
                                val sub = listOf(card.fields.company, card.fields.title)
                                    .filter { it.isNotBlank() && it != card.fields.displayName }
                                    .joinToString(" · ")
                                if (sub.isNotEmpty()) Text(sub, style = MaterialTheme.typography.bodyMedium)
                            }
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CardDetailScreen(
    viewModel: CardDetailViewModel,
    onBack: () -> Unit,
    onEdit: () -> Unit,
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    var confirmDelete by rememberSaveable { mutableStateOf(false) }
    LaunchedEffect(Unit) { viewModel.refresh() }
    LaunchedEffect(state.deleted) { if (state.deleted) onBack() }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(state.card?.fields?.displayName ?: "명함") },
                navigationIcon = { TextButton(onClick = onBack) { Text("뒤로") } },
                actions = {
                    TextButton(onClick = onEdit, enabled = state.card != null && !state.busy) { Text("수정") }
                    TextButton(onClick = { confirmDelete = true }, enabled = state.card != null && !state.busy) { Text("삭제") }
                },
            )
        },
    ) { padding ->
        Column(
            Modifier.padding(padding).padding(16.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            val fields = state.card?.fields
            if (fields == null) {
                if (state.loading) CircularProgressIndicator()
            } else {
                FIELD_LABELS.forEach { (field, label) ->
                    val value = fields[field]
                    if (value.isNotBlank()) LabeledValue(label, value)
                    if (field == CardField.TITLE && fields.phones.isNotEmpty()) {
                        LabeledValue("전화번호", fields.phones.joinToString("\n"))
                    }
                }
            }
        }
    }

    if (confirmDelete) {
        AlertDialog(
            onDismissRequest = { confirmDelete = false },
            title = { Text("명함 삭제") },
            text = { Text("이 명함을 지울까요? 되돌릴 수 없습니다.") },
            confirmButton = {
                TextButton(onClick = { confirmDelete = false; viewModel.delete() }) { Text("삭제") }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("취소") } },
        )
    }
}

@Composable
private fun LabeledValue(label: String, value: String) {
    Column {
        Text(label, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
        Text(value, style = MaterialTheme.typography.bodyLarge)
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CardEditScreen(
    viewModel: CardEditViewModel,
    isNew: Boolean,
    onBack: () -> Unit,
    onSaved: (String) -> Unit,
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(state.savedId) { state.savedId?.let(onSaved) }
    LaunchedEffect(state.gone) { if (state.gone) onBack() }
    val editable = state.editable
    // 저장 중에 화면을 떠나면 등록 요청 번호를 잃어 명함이 두 장 생길 수 있다. 저장이 끝날 때까지 뒤로가기를 막는다.
    BackHandler(enabled = state.saving) {}

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(if (isNew) "명함 추가" else "명함 수정") },
                navigationIcon = { TextButton(onClick = onBack, enabled = !state.saving) { Text("취소") } },
                actions = {
                    TextButton(onClick = viewModel::save, enabled = editable) {
                        Text(if (state.saving) "저장 중" else "저장")
                    }
                },
            )
        },
    ) { padding ->
        Column(
            Modifier.padding(padding).imePadding().padding(16.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (state.changedElsewhere) {
                Card {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("다른 곳에서 이 명함을 먼저 고쳤습니다. 최신 내용을 다시 불러온 뒤 고쳐 주세요.")
                        state.message?.takeIf { !state.loading }?.let {
                            Text(it, color = MaterialTheme.colorScheme.error)
                        }
                        Button(onClick = viewModel::reload, enabled = !state.loading) { Text("다시 불러오기") }
                    }
                }
            } else if (state.loadFailed) {
                Card {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("명함을 불러오지 못했습니다: ${state.message}", color = MaterialTheme.colorScheme.error)
                        Button(onClick = viewModel::reload, enabled = !state.loading) { Text("다시 시도") }
                    }
                }
            } else {
                state.message?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            }
            if (state.loading) CircularProgressIndicator()
            CardForm(state.form, state.fieldErrors, editable, viewModel)
        }
    }
}

@Composable
private fun CardForm(form: CardFields, errors: Map<String, String>, enabled: Boolean, viewModel: CardEditViewModel) {
    FIELD_LABELS.forEach { (field, label) ->
        val error = errors[field.key]
        OutlinedTextField(
            value = form[field],
            onValueChange = { viewModel.change(field, it) },
            label = { Text(label) },
            enabled = enabled,
            isError = error != null,
            supportingText = error?.let { { Text(it) } },
            singleLine = field != CardField.MEMO && field != CardField.ADDRESS,
            minLines = if (field == CardField.MEMO) 3 else 1,
            keyboardOptions = KeyboardOptions(
                keyboardType = when (field) {
                    CardField.EMAIL -> KeyboardType.Email
                    CardField.WEBSITE -> KeyboardType.Uri
                    else -> KeyboardType.Text
                },
            ),
            modifier = Modifier.fillMaxWidth(),
        )
        if (field == CardField.TITLE) PhoneFields(form.phones, errors, enabled, viewModel)
    }
}

@Composable
private fun PhoneFields(phones: List<String>, errors: Map<String, String>, enabled: Boolean, viewModel: CardEditViewModel) {
    errors["phones"]?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    phones.forEachIndexed { index, phone ->
        val error = errors[phoneErrorKey(index)]
        Row(verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(
                value = phone,
                onValueChange = { viewModel.changePhone(index, it) },
                label = { Text(if (phones.size > 1) "전화번호 ${index + 1}" else "전화번호") },
                enabled = enabled,
                isError = error != null,
                supportingText = error?.let { { Text(it) } },
                singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                modifier = Modifier.weight(1f),
            )
            if (phones.size > 1) TextButton(onClick = { viewModel.removePhone(index) }, enabled = enabled) { Text("빼기") }
        }
    }
    OutlinedButton(onClick = viewModel::addPhone, enabled = enabled) { Text("전화번호 추가") }
}
