package dev.namecard.app.cards.ui

import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.DropdownMenu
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
import dev.namecard.app.shared.ui.Button
import androidx.compose.material3.Card
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.style.TextOverflow
import dev.namecard.app.shared.ui.InitialAvatar
import dev.namecard.app.shared.ui.ThemeMode
import dev.namecard.app.shared.ui.ThemeModeDialog
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dev.namecard.app.cards.data.CardPhotoCache
import dev.namecard.app.cards.domain.CardField
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.NOTE_MAX_LENGTH
import dev.namecard.app.cards.domain.Note
import dev.namecard.app.cards.domain.NoteSource
import dev.namecard.app.cards.domain.PHONES_KEY
import dev.namecard.app.cards.domain.contactDraftOf
import dev.namecard.app.cards.domain.noteShareText
import dev.namecard.app.cards.domain.deleteUndoLossWarning
import dev.namecard.app.cards.domain.noteLength
import dev.namecard.app.shared.LeaveWithoutSavingDialog
import dev.namecard.app.shared.shareText
import java.time.ZoneId
import java.time.format.DateTimeFormatter

// 화면 계층: 명함 목록, 상세, 입력·수정 화면

internal val FIELD_LABELS = linkedMapOf(
    CardField.NAME to "이름",
    CardField.COMPANY to "회사",
    CardField.DEPARTMENT to "부서",
    CardField.TITLE to "직함",
    CardField.EMAIL to "이메일",
    CardField.ADDRESS to "주소",
    CardField.WEBSITE to "홈페이지",
)

private val NOTE_TIME = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm")

private fun Note.caption(): String {
    val source = when (source) {
        NoteSource.HANDWRITING -> "펜 글씨"
        NoteSource.TYPED -> "직접 입력"
        NoteSource.MERGED -> "예전 정보(명함 합칠 때 남김)"
    }
    val time = NOTE_TIME.format(createdAt.atZone(ZoneId.systemDefault()))
    return if (updatedAt != createdAt) "$source · $time · 고침" else "$source · $time"
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CardListScreen(
    viewModel: CardListViewModel,
    onOpen: (String) -> Unit,
    onAdd: () -> Unit,
    onAccount: () -> Unit,
    // 화면 모드(폰 설정 따름, 라이트, 다크). null이면 [더보기]에 화면 모드 메뉴를 보이지 않는다
    themeMode: ThemeMode? = null,
    onThemeMode: (ThemeMode) -> Unit = {},
    // 다른 기능이 검색 칸 아래에 붙이는 거르기 줄(예: 관계 분류)과, 그 거르기로 보일 명함 번호(null이면 모두)
    filterContent: @Composable () -> Unit = {},
    allowedIds: Set<String>? = null,
    // 명함 사진을 받아 두는 곳. 없으면 사진 없이 보인다
    photos: CardPhotoCache? = null,
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val shownCards = allowedIds?.let { ids -> state.visibleCards.filter { it.id in ids } } ?: state.visibleCards
    // 이 화면에 들어올 때마다 다시 불러온다
    // 처음 열 때와 앱으로 돌아올 때마다 다시 받는다(받은 사진이 지워졌을 수 있다)
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { viewModel.refresh() }

    var showExport by rememberSaveable { mutableStateOf(false) }
    var showMore by remember { mutableStateOf(false) }
    var showThemeMode by rememberSaveable { mutableStateOf(false) }
    val snackbar = remember { SnackbarHostState() }
    ExportEffects(state.export, viewModel)
    // 파일이 준비되거나 결과가 나오면 내보내기 창을 닫고 결과를 아래에 알린다
    LaunchedEffect(state.export.ready, state.export.message) {
        if (state.export.ready != null || state.export.message != null) showExport = false
        state.export.message?.let {
            snackbar.showSnackbar(it)
            viewModel.exportMessageShown()
        }
    }
    if (showExport) {
        ExportDialog(
            preparing = state.export.preparing,
            onDismiss = { showExport = false },
            onExport = viewModel::prepareExport,
        )
    }

    if (showThemeMode && themeMode != null) {
        ThemeModeDialog(
            current = themeMode,
            onSelect = { onThemeMode(it); showThemeMode = false },
            onDismiss = { showThemeMode = false },
        )
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("명함") },
                // 회의, 교환, 인맥은 아래쪽 탭으로 간다. 자주 쓰지 않는 내보내기와 계정은 "더보기" 메뉴에 둔다
                actions = {
                    Box {
                        TextButton(onClick = { showMore = true }) { Text("더보기") }
                        DropdownMenu(expanded = showMore, onDismissRequest = { showMore = false }) {
                            DropdownMenuItem(text = { Text("파일로 내보내기") }, onClick = { showMore = false; showExport = true })
                            if (themeMode != null) {
                                DropdownMenuItem(text = { Text("화면 모드") }, onClick = { showMore = false; showThemeMode = true })
                            }
                            DropdownMenuItem(text = { Text("계정") }, onClick = { showMore = false; onAccount() })
                        }
                    }
                },
            )
        },
        snackbarHost = { SnackbarHost(snackbar) },
        floatingActionButton = { ExtendedFloatingActionButton(onClick = onAdd) { Text("명함 추가") } },
    ) { padding ->
        Column(Modifier.padding(padding).fillMaxSize()) {
        Box(Modifier.weight(1f).fillMaxWidth()) {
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
                    verticalArrangement = Arrangement.spacedBy(4.dp),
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
                    item {
                        OutlinedTextField(
                            value = state.query,
                            onValueChange = viewModel::changeQuery,
                            label = { Text("이름, 회사, 전화번호로 찾기") },
                            singleLine = true,
                            trailingIcon = if (state.query.isNotEmpty()) {
                                { TextButton(onClick = { viewModel.changeQuery("") }) { Text("지우기") } }
                            } else {
                                null
                            },
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                    item { filterContent() }
                    if (shownCards.isEmpty()) {
                        item { Text("찾는 명함이 없습니다.", Modifier.padding(vertical = 16.dp)) }
                    }
                    items(shownCards, key = { it.id }) { card ->
                        // 메신저 친구 목록처럼: 둥근 사진(없으면 이름 첫 글자), 이름, 그 아래 회사·직함 한 줄
                        Row(
                            Modifier.fillMaxWidth().clip(MaterialTheme.shapes.medium).clickable { onOpen(card.id) }.padding(horizontal = 4.dp, vertical = 10.dp),
                            horizontalArrangement = Arrangement.spacedBy(14.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            if (card.photoId != null && photos != null) {
                                CardPhotoImage(card, photos, 48.dp)
                            } else {
                                InitialAvatar(card.fields.displayName, card.fields.company, 48.dp)
                            }
                            Column(Modifier.weight(1f)) {
                                Text(card.fields.displayName, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                val sub = listOf(card.fields.company, card.fields.title)
                                    .filter { it.isNotBlank() && it != card.fields.displayName }
                                    .joinToString(" · ")
                                if (sub.isNotEmpty()) {
                                    Text(
                                        sub,
                                        style = MaterialTheme.typography.bodyMedium,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                }
                            }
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
    onMerge: (String) -> Unit, // 고른 후보 명함 번호로 비교 화면을 연다
    // 다른 기능이 명함 화면 아래에 붙이는 내용(예: 이 사람과 한 회의). 명함 기능은 그 기능을 모른다
    extraContent: @Composable () -> Unit = {},
    photos: CardPhotoCache? = null,
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    var confirmDelete by rememberSaveable { mutableStateOf(false) }
    var noteToDelete by rememberSaveable { mutableStateOf<String?>(null) }
    var undoTarget by rememberSaveable { mutableStateOf<String?>(null) } // 되돌리기를 확인할 합친 기록 번호
    // 연락처 앱이나 공유 창을 열지 못했을 때 안내
    var openFailure by rememberSaveable { mutableStateOf<String?>(null) }
    val context = LocalContext.current
    // 처음 열 때와 앱으로 돌아올 때마다 다시 받는다(상대가 사진을 지우거나 비공개로 돌렸을 수 있다)
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { viewModel.refresh() }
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
            val card = state.card
            if (card == null) {
                if (state.loading) CircularProgressIndicator()
            } else {
                val fields = card.fields
                CardPhotoSection(card, state, photos, viewModel)
                FIELD_LABELS.forEach { (field, label) ->
                    val value = fields[field]
                    if (value.isNotBlank()) LabeledValue(label, value)
                    if (field == CardField.TITLE && fields.phones.isNotEmpty()) {
                        LabeledValue("전화번호", fields.phones.joinToString("\n"))
                    }
                }
                OutlinedButton(onClick = {
                    if (!openContactInsert(context, contactDraftOf(fields))) openFailure = "연락처 앱을 열지 못했습니다."
                }) { Text("폰 연락처에 저장") }
                openFailure?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                NotesSection(
                    card.notes, state.noteMessage, enabled = !state.busy, viewModel,
                    onDelete = { noteToDelete = it },
                    onShare = { note ->
                        if (!shareText(context, noteShareText(note), "메모 보내기")) openFailure = "메모를 보낼 앱을 열지 못했습니다."
                    },
                )
                MergeSection(state, viewModel, onUndo = { undoTarget = it })
                extraContent()
            }
        }
    }

    if (confirmDelete) {
        AlertDialog(
            onDismissRequest = { confirmDelete = false },
            title = { Text("명함 삭제") },
            text = {
                // 이 명함으로 합친 기록도 함께 지워지므로, 되돌릴 수 있던 합치기가 있으면 함께 알린다
                val loss = deleteUndoLossWarning(state.mergeRecords)
                Text(if (loss == null) "이 명함을 지울까요? 되돌릴 수 없습니다." else "이 명함을 지울까요? 되돌릴 수 없습니다.\n\n$loss")
            },
            confirmButton = {
                TextButton(onClick = { confirmDelete = false; viewModel.delete() }) { Text("삭제") }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("취소") } },
        )
    }

    noteToDelete?.let { noteId ->
        AlertDialog(
            onDismissRequest = { noteToDelete = null },
            title = { Text("메모 삭제") },
            text = { Text("이 메모를 지울까요? 되돌릴 수 없습니다.") },
            confirmButton = {
                TextButton(onClick = { noteToDelete = null; viewModel.deleteNote(noteId) }) { Text("삭제") }
            },
            dismissButton = { TextButton(onClick = { noteToDelete = null }) { Text("취소") } },
        )
    }

    state.editor?.let { editor -> NoteEditorDialog(editor, viewModel) }

    state.candidates?.let { candidates ->
        MergeCandidatesDialog(
            candidates = candidates,
            onPick = { otherId -> viewModel.dismissCandidates(); onMerge(otherId) },
            onDismiss = viewModel::dismissCandidates,
        )
    }

    undoTarget?.let { mergeId ->
        // 그사이 기록이 사라졌으면(기한이 지나 정리됨 등) 창을 띄우지 않는다
        val record = state.mergeRecords.firstOrNull { it.mergeId == mergeId }
        if (record != null) {
            AlertDialog(
                onDismissRequest = { undoTarget = null },
                title = { Text("합치기 되돌리기") },
                text = {
                    Text(
                        "\"${record.sourceName.ifBlank { "이름 없는 명함" }}\" 명함을 다시 따로 만들고, 그 명함에서 옮겨 온 메모를 돌려놓습니다.",
                    )
                },
                confirmButton = {
                    TextButton(onClick = { undoTarget = null; viewModel.undoMerge(record) }) { Text("되돌리기") }
                },
                dismissButton = { TextButton(onClick = { undoTarget = null }) { Text("취소") } },
            )
        }
    }
}

private val MERGE_DATE = DateTimeFormatter.ofPattern("yyyy-MM-dd")

/** 다른 명함과 합치기 버튼과, 아직 되돌릴 수 있는 합친 기록. */
@Composable
private fun MergeSection(state: CardDetailState, viewModel: CardDetailViewModel, onUndo: (String) -> Unit) {
    Text("같은 사람 명함 합치기", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
    state.mergeMessage?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
    state.mergeRecordsError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    state.mergeRecords.forEach { record ->
        Row(verticalAlignment = Alignment.CenterVertically) {
            val until = MERGE_DATE.format(record.undoUntil.atZone(ZoneId.systemDefault()))
            Text(
                "\"${record.sourceName.ifBlank { "이름 없는 명함" }}\" 명함을 합쳤습니다. ${until}까지 되돌릴 수 있습니다.",
                style = MaterialTheme.typography.bodyMedium,
                modifier = Modifier.weight(1f),
            )
            TextButton(onClick = { onUndo(record.mergeId) }, enabled = !state.busy) { Text("되돌리기") }
        }
    }
    OutlinedButton(
        onClick = { viewModel.findCandidates() },
        enabled = !state.busy && !state.candidatesLoading,
    ) { Text(if (state.candidatesLoading) "찾는 중" else "다른 명함과 합치기") }
}

@Composable
private fun NotesSection(
    notes: List<Note>,
    message: String?,
    enabled: Boolean,
    viewModel: CardDetailViewModel,
    onDelete: (String) -> Unit,
    onShare: (Note) -> Unit,
) {
    Text("메모", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
    message?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    if (notes.isEmpty()) Text("메모가 없습니다.", style = MaterialTheme.typography.bodyMedium)
    notes.forEach { note ->
        // 합칠 때 서버가 남긴 "예전 정보" 메모는 색을 달리해 직접 쓴 메모와 구별한다
        val colors = if (note.source == NoteSource.MERGED) {
            CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer)
        } else {
            CardDefaults.cardColors()
        }
        Card(Modifier.fillMaxWidth(), colors = colors) {
            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(note.text, style = MaterialTheme.typography.bodyLarge)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(note.caption(), style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
                    TextButton(onClick = { onShare(note) }) { Text("공유") }
                    TextButton(onClick = { viewModel.startEditNote(note) }, enabled = enabled) { Text("수정") }
                    TextButton(onClick = { onDelete(note.id) }, enabled = enabled) { Text("삭제") }
                }
            }
        }
    }
    OutlinedButton(onClick = viewModel::startAddNote, enabled = enabled) { Text("메모 추가") }
}

@Composable
private fun NoteEditorDialog(editor: NoteEditor, viewModel: CardDetailViewModel) {
    AlertDialog(
        onDismissRequest = viewModel::cancelNote,
        title = { Text(if (editor.noteId == null) "메모 추가" else "메모 수정") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                // 다른 곳에서 먼저 고친 경우: 그 내용을 보고 내 내용을 고쳐 다시 저장한다
                editor.latestText?.let { latest ->
                    LabeledValue("다른 곳에서 고친 최신 내용", latest)
                }
                NoteTextField(
                    text = editor.text,
                    onChange = viewModel::changeNoteText,
                    enabled = !editor.saving,
                    error = editor.error,
                )
            }
        },
        confirmButton = {
            val tooLong = noteLength(editor.text) > NOTE_MAX_LENGTH
            TextButton(onClick = viewModel::saveNote, enabled = !editor.saving && editor.text.isNotBlank() && !tooLong) {
                Text(if (editor.saving) "저장 중" else "저장")
            }
        },
        dismissButton = { TextButton(onClick = viewModel::cancelNote, enabled = !editor.saving) { Text("취소") } },
    )
}

/**
 * 메모 입력 칸. 아래에 글자 수("1850/2000")를 보여 주고, 상한을 넘으면 칸과 글자 수를 오류 색으로 바꾼다.
 * 서버가 거절하기 전에 넘었음을 알 수 있게 하기 위해서다.
 */
@Composable
private fun NoteTextField(
    text: String,
    onChange: (String) -> Unit,
    enabled: Boolean,
    error: String?,
    label: String? = null,
) {
    val length = noteLength(text)
    val tooLong = length > NOTE_MAX_LENGTH
    OutlinedTextField(
        value = text,
        onValueChange = onChange,
        label = label?.let { { Text(it) } },
        enabled = enabled,
        isError = error != null || tooLong,
        supportingText = {
            Row {
                Text(
                    error ?: if (tooLong) "${NOTE_MAX_LENGTH}자를 넘을 수 없습니다" else "",
                    modifier = Modifier.weight(1f),
                )
                Text("$length/$NOTE_MAX_LENGTH")
            }
        },
        minLines = 3,
        modifier = Modifier.fillMaxWidth(),
    )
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
    // 고친 내용이 있으면 [취소]와 시스템 뒤로에서 먼저 묻는다
    var confirmLeave by rememberSaveable { mutableStateOf(false) }
    fun leave() = if (state.hasUnsavedChanges) confirmLeave = true else onBack()
    BackHandler(enabled = state.saving || state.hasUnsavedChanges) { if (!state.saving) confirmLeave = true }
    if (confirmLeave) {
        LeaveWithoutSavingDialog(onLeave = { confirmLeave = false; onBack() }, onStay = { confirmLeave = false })
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(if (isNew) "명함 추가" else "명함 수정") },
                navigationIcon = { TextButton(onClick = ::leave, enabled = !state.saving) { Text("취소") } },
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
                state.notice?.let { Text(it, color = MaterialTheme.colorScheme.primary) }
            }
            if (state.loading) CircularProgressIndicator()
            if (viewModel.canScan) CardScanSection(state, viewModel::scan, viewModel::retryScan)
            CardForm(state.form, state.fieldErrors, state.conflicts, editable, viewModel)
            // 메모는 새 명함일 때 첫 메모만 여기서 쓴다. 이미 있는 명함의 메모는 상세 화면의 메모 목록에서 다룬다.
            if (isNew) {
                // 손글씨 메모는 촬영으로 읽었거나 사용자가 이미 적었을 때만 보인다
                if (state.handwritingNote.isNotEmpty() || state.fieldErrors.containsKey(HANDWRITING_NOTE_ERROR_KEY)) {
                    NoteTextField(
                        text = state.handwritingNote,
                        onChange = viewModel::changeHandwritingNote,
                        enabled = editable,
                        error = state.fieldErrors[HANDWRITING_NOTE_ERROR_KEY],
                        label = "손글씨 메모(명함에 펜으로 적은 글씨)",
                    )
                }
                NoteTextField(
                    text = state.firstNote,
                    onChange = viewModel::changeFirstNote,
                    enabled = editable,
                    error = state.fieldErrors[FIRST_NOTE_ERROR_KEY],
                    label = "메모",
                )
            }
        }
    }
}

@Composable
private fun CardForm(
    form: CardFields,
    errors: Map<String, String>,
    conflicts: Map<String, String>,
    enabled: Boolean,
    viewModel: CardEditViewModel,
) {
    FIELD_LABELS.forEach { (field, label) ->
        val error = errors[field.key]
        val conflict = conflicts[field.key]
        OutlinedTextField(
            value = form[field],
            onValueChange = { viewModel.change(field, it) },
            label = { Text(label) },
            enabled = enabled,
            isError = error != null,
            // 오류가 먼저다. 충돌 칸은 다른 곳에서 고친 값을 보여 주고, 내 값을 그대로 둘지 사용자가 정한다
            supportingText = when {
                error != null -> { { Text(error) } }
                conflict != null -> { { ConflictText(conflict) } }
                else -> null
            },
            singleLine = field != CardField.ADDRESS,
            keyboardOptions = KeyboardOptions(
                keyboardType = when (field) {
                    CardField.EMAIL -> KeyboardType.Email
                    CardField.WEBSITE -> KeyboardType.Uri
                    else -> KeyboardType.Text
                },
            ),
            modifier = Modifier.fillMaxWidth(),
        )
        if (field == CardField.TITLE) PhoneFields(form.phones, errors, conflicts[PHONES_KEY], enabled, viewModel)
    }
}

@Composable
private fun ConflictText(latest: String) {
    Text(
        "다른 곳에서 고친 값: ${latest.ifEmpty { "(빈 칸)" }}",
        color = MaterialTheme.colorScheme.tertiary,
    )
}

@Composable
private fun PhoneFields(
    phones: List<String>,
    errors: Map<String, String>,
    conflict: String?,
    enabled: Boolean,
    viewModel: CardEditViewModel,
) {
    errors["phones"]?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    conflict?.let { ConflictText(it) }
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
