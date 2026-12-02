package dev.namecard.app.exchange.ui

import android.graphics.BitmapFactory
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import dev.namecard.app.shared.ui.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import dev.namecard.app.exchange.data.NfcShare
import dev.namecard.app.exchange.data.NfcState
import dev.namecard.app.exchange.data.canSendByNfc
import dev.namecard.app.exchange.data.nfcState
import dev.namecard.app.exchange.data.qrModules
import dev.namecard.app.exchange.data.scanQr
import dev.namecard.app.exchange.data.squarePhotoJpeg
import dev.namecard.app.exchange.data.NfcReading
import dev.namecard.app.exchange.domain.CardContent
import dev.namecard.app.exchange.domain.CardField
import dev.namecard.app.exchange.domain.WebCardLink
import dev.namecard.app.shared.findActivity
import dev.namecard.app.shared.ui.InitialAvatar
import dev.namecard.app.shared.ui.CardScanPanel
import dev.namecard.app.shared.ui.rememberCardScanLaunchers
import dev.namecard.app.shared.shareText
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

// 화면 계층: [교환] 탭 첫 화면, 내 전자명함(사진, 편집, 공개 칸, QR, 링크 새로 만들기, NFC로 주기),
// 웹 명함 미리보기와 [교환 요청], 받은 교환 요청(승인, 거절), NFC로 받기.

/**
 * 아래쪽 [교환] 탭의 첫 화면. 명함을 주는 길(내 명함: QR, 링크, NFC)과 받는 길(QR 읽기, NFC 받기),
 * 받은 교환 요청을 한곳에 모은다. 받은 요청 수는 탭의 배지와 같은 값을 쓴다.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ExchangeHomeScreen(
    badge: ExchangeBadgeViewModel,
    apiBase: String,
    onMyCard: () -> Unit,
    onIncoming: () -> Unit,
    onNfc: () -> Unit,
    onToken: (String) -> Unit,
    // 개발 빌드에서만 넘긴다: 두 폰이 같은 화면으로 맞대는 NFC 교환 실험. null이면 버튼을 보이지 않는다
    onNfcExperiment: (() -> Unit)? = null,
) {
    // 다시 세는 일은 탭 막대 쪽(MainActivity)이 맡는다. 이 화면은 같은 값을 보여 주기만 한다
    val count by badge.count.collectAsStateWithLifecycle()
    val context = LocalContext.current
    Scaffold(topBar = { TopAppBar(title = { Text("명함 교환") }) }) { padding ->
        Column(
            Modifier.padding(padding).padding(16.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            if (count > 0) {
                Button(onClick = onIncoming, modifier = Modifier.fillMaxWidth()) { Text("받은 교환 요청 ${count}건") }
            } else {
                OutlinedButton(onClick = onIncoming, modifier = Modifier.fillMaxWidth()) { Text("받은 교환 요청 보기") }
            }
            Text("내 명함 주기", style = MaterialTheme.typography.titleMedium)
            Text("상대에게 QR을 보여 주거나, 링크를 보내거나, 폰 뒤를 맞대 줍니다.", style = MaterialTheme.typography.bodySmall)
            Button(onClick = onMyCard, modifier = Modifier.fillMaxWidth()) { Text("내 명함 열기") }
            Text("상대 명함 받기", style = MaterialTheme.typography.titleMedium)
            Text("상대의 명함 QR을 찍거나, 상대가 내 명함 화면을 연 폰에 뒤를 맞댑니다.", style = MaterialTheme.typography.bodySmall)
            OutlinedButton(
                onClick = {
                    scanQr(
                        context,
                        onText = { text ->
                            val token = WebCardLink.tokenOf(text, apiBase)
                            if (token == null) {
                                Toast.makeText(context, "인연노트의 명함 QR이 아닙니다", Toast.LENGTH_SHORT).show()
                            } else {
                                onToken(token)
                            }
                        },
                        onCancel = {},
                        onError = { Toast.makeText(context, it, Toast.LENGTH_LONG).show() },
                    )
                },
                modifier = Modifier.fillMaxWidth(),
            ) { Text("QR 읽기") }
            OutlinedButton(onClick = onNfc, modifier = Modifier.fillMaxWidth()) { Text("NFC로 받기") }
            onNfcExperiment?.let { open ->
                TextButton(onClick = open, modifier = Modifier.fillMaxWidth()) { Text("NFC 교환 (실험)") }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MyCardScreen(
    viewModel: MyCardViewModel,
    onBack: () -> Unit,
    apiBase: String = "",
    // 맞댄 상대(받는 폰)가 자기 웹 명함 주소를 보내 왔을 때. 상대 명함 미리보기로 간다
    onPeerToken: (String) -> Unit = {},
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val snackbar = remember { SnackbarHostState() }
    val context = LocalContext.current
    var confirmRenew by remember { mutableStateOf(false) }
    var confirmDeletePhoto by remember { mutableStateOf(false) }
    // 사진 고르기 창(Photo Picker): 고른 그림 하나만 앱에 넘어와 저장소 권한을 묻지 않는다
    val pickPhoto = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) viewModel.uploadPhoto { withContext(Dispatchers.IO) { squarePhotoJpeg(context, uri) } }
    }
    // 처음 열 때만 불러온다. 화면을 돌려 다시 그릴 때 불러오면 저장하지 않은 수정과 읽어서 채운 칸을 덮어쓴다
    LaunchedEffect(Unit) { if (!viewModel.state.value.loaded) viewModel.load() }
    // 명함 촬영 실행기는 화면 맨 위에서 만든다. 촬영 칸은 목록의 한 줄이라 스크롤하면 사라질 수 있기 때문이다
    val scanLaunchers = rememberCardScanLaunchers(viewModel::scan)
    LaunchedEffect(state.message) {
        state.message?.let {
            snackbar.showSnackbar(it)
            viewModel.messageShown()
        }
    }
    // 이 화면이 앞에 보이는 동안에만 NFC로 웹 명함 주소를 내보낸다. 홈 버튼 등으로 가려지면 바로 지운다.
    // 저장하지 않은 수정이 있으면 내보내지 않는다(QR과 링크 보내기를 숨기는 것과 같다). 맞댄 상대 주소가 와서
    // 미리보기로 넘어가면 고치던 내용이 사라지기 때문이다
    val link = state.webLink
    // 명함을 읽는 중에도 내보내지 않는다. 그사이 교환이 끝나 미리보기로 넘어가면 읽던 결과가 사라진다
    val sharing = link.takeIf { !state.dirty && !state.scanning }
    LifecycleResumeEffect(sharing) {
        NfcShare.uri = sharing
        onPauseOrDispose { NfcShare.uri = null }
    }
    // 한 번 맞댈 때 상대도 자기 주소를 보낸다(쌍방향). 이 화면이 앞에 있을 때만 받고, 한 번만 미리보기를 연다.
    // 이 앱 서버의 웹 명함 주소가 아니거나 내 주소면 무시한다
    val lifecycleOwner = LocalLifecycleOwner.current
    val peerHandler by rememberUpdatedState(onPeerToken)
    val myToken by rememberUpdatedState(link?.let { WebCardLink.tokenOf(it, apiBase) })
    val busyScanning by rememberUpdatedState(state.scanning)
    LaunchedEffect(lifecycleOwner, apiBase) {
        var handled = false
        lifecycleOwner.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            NfcShare.peerUris.collect { peer ->
                val token = WebCardLink.tokenOf(peer, apiBase)
                if (!handled && !busyScanning && token != null && token != myToken) {
                    handled = true
                    peerHandler(token)
                }
            }
        }
    }
    // 앱 전체가 잡아 둔 읽기 모드를 이 화면에서만 끈다. 읽기 모드에서는 카드 흉내가 꺼져 상대가 읽을 수 없다
    val nfcActivity = LocalContext.current.findActivity()
    DisposableEffect(nfcActivity) {
        val pause = nfcActivity?.let(NfcReading::pause)
        onDispose { pause?.let(NfcReading::resume) }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("내 전자명함") },
                navigationIcon = { TextButton(onClick = onBack) { Text("뒤로") } },
                actions = {
                    TextButton(onClick = viewModel::save, enabled = state.canSave) { Text("저장") }
                },
            )
        },
        snackbarHost = { SnackbarHost(snackbar) },
    ) { padding ->
        LazyColumn(
            Modifier.padding(padding),
            contentPadding = PaddingValues(16.dp, 8.dp, 16.dp, 32.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (state.loading) item { CircularProgressIndicator() }
            state.error?.let { error ->
                item {
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(error, color = MaterialTheme.colorScheme.error)
                        TextButton(onClick = viewModel::load) { Text("다시 불러오기") }
                    }
                }
            }
            item {
                PhotoRow(
                    photo = state.photo,
                    hasPhoto = state.photoId != null,
                    public = state.photoPublic,
                    canChange = state.canChangePhoto,
                    choiceUnsaved = state.photoChoiceUnsaved,
                    canTogglePublic = state.loaded && !state.saving,
                    onPick = { pickPhoto.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) },
                    onDelete = { confirmDeletePhoto = true },
                    onPublic = viewModel::togglePhotoPublic,
                )
            }
            if (link != null && !state.dirty) {
                item { QrBlock(link, state.photo.takeIf { state.savedPhotoPublic }) }
                item {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = { shareText(context, link, "내 명함 링크 보내기") }) { Text("링크 보내기") }
                        OutlinedButton(onClick = { confirmRenew = true }, enabled = state.canSave) { Text("링크 새로 만들기") }
                    }
                }
                item { NfcSendHint() }
            } else if (link != null) {
                item { Text("고친 내용을 저장하면 QR이 다시 보이고 NFC로도 다시 줍니다.", style = MaterialTheme.typography.bodySmall) }
            } else if (!state.loading) {
                item { Text("내 명함을 저장하면 QR과 링크가 생깁니다. 처음에는 이름, 회사, 직함과 사진만 공개합니다.") }
            }
            if (viewModel.canScan) {
                item {
                    CardScanPanel(
                        hint = "내 종이 명함을 찍으면 칸을 채워 드립니다. 확인한 뒤 [저장]을 눌러야 반영됩니다.",
                        scanning = state.scanning,
                        enabled = state.editable,
                        error = state.scanError,
                        canRetry = state.canRetryScan,
                        launchers = scanLaunchers,
                        onRetry = viewModel::retryScan,
                    )
                }
            }
            item {
                Text(
                    "켜 둔 칸만 상대에게 보입니다. 메모는 공개되지 않습니다.",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            items(CardField.entries, key = { it.wire }) { field ->
                FieldRow(
                    field = field,
                    value = if (field == CardField.PHONES) state.phonesText else state.form.valueOf(field),
                    public = field in state.publicFields,
                    enabled = state.editable,
                    onValue = { v -> if (field == CardField.PHONES) viewModel.editPhones(v) else viewModel.edit { it.with(field, v) } },
                    onPublic = { viewModel.togglePublic(field, it) },
                )
            }
        }
    }

    if (confirmRenew) {
        AlertDialog(
            onDismissRequest = { confirmRenew = false },
            title = { Text("링크를 새로 만들까요?") },
            text = { Text("이전에 보낸 링크와 QR은 바로 열리지 않게 됩니다. 이미 받은 사람의 명함 목록은 그대로입니다.") },
            confirmButton = {
                TextButton(onClick = { confirmRenew = false; viewModel.renewLink() }) { Text("새로 만들기") }
            },
            dismissButton = { TextButton(onClick = { confirmRenew = false }) { Text("취소") } },
        )
    }
    if (confirmDeletePhoto) {
        AlertDialog(
            onDismissRequest = { confirmDeletePhoto = false },
            title = { Text("사진을 지울까요?") },
            text = { Text("웹 명함과 교환 화면에서 사진이 바로 사라집니다.") },
            confirmButton = {
                TextButton(onClick = { confirmDeletePhoto = false; viewModel.deletePhoto() }) { Text("지우기") }
            },
            dismissButton = { TextButton(onClick = { confirmDeletePhoto = false }) { Text("취소") } },
        )
    }
}

/** 동그랗게 자른 사진. 그림을 읽지 못하면 아무것도 그리지 않는다. */
@Composable
private fun PhotoAvatar(photo: ByteArray, size: Dp) {
    val bitmap = remember(photo) { BitmapFactory.decodeByteArray(photo, 0, photo.size)?.asImageBitmap() } ?: return
    Image(
        bitmap = bitmap,
        contentDescription = "명함 사진",
        contentScale = ContentScale.Crop,
        modifier = Modifier.size(size).clip(CircleShape),
    )
}

@Composable
private fun PhotoRow(
    photo: ByteArray?,
    hasPhoto: Boolean,
    public: Boolean,
    canChange: Boolean,
    choiceUnsaved: Boolean,
    canTogglePublic: Boolean,
    onPick: () -> Unit,
    onDelete: () -> Unit,
    onPublic: (Boolean) -> Unit,
) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        if (photo != null) PhotoAvatar(photo, 72.dp)
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("사진(얼굴 사진이나 로고)", style = MaterialTheme.typography.labelLarge)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = onPick, enabled = canChange, contentPadding = PaddingValues(horizontal = 10.dp)) {
                    Text(if (hasPhoto) "사진 바꾸기" else "사진 고르기")
                }
                if (hasPhoto) {
                    TextButton(onClick = onDelete, enabled = canChange) { Text("사진 지우기") }
                }
            }
            if (choiceUnsaved) {
                Text("사진 공개 설정을 바꿨습니다. [저장]한 뒤 사진을 바꿀 수 있습니다.", style = MaterialTheme.typography.bodySmall)
            } else if (!canChange && !hasPhoto) {
                Text("내 명함을 한 번 저장하면 사진을 넣을 수 있습니다.", style = MaterialTheme.typography.bodySmall)
            }
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Switch(checked = public, onCheckedChange = onPublic, enabled = canTogglePublic)
            Text(if (public) "공개" else "비공개", style = MaterialTheme.typography.labelSmall)
        }
    }
}

private fun CardContent.with(field: CardField, value: String): CardContent = when (field) {
    CardField.NAME -> copy(name = value)
    CardField.COMPANY -> copy(company = value)
    CardField.DEPARTMENT -> copy(department = value)
    CardField.TITLE -> copy(title = value)
    CardField.PHONES -> this
    CardField.EMAIL -> copy(email = value)
    CardField.ADDRESS -> copy(address = value)
    CardField.WEBSITE -> copy(website = value)
    CardField.CAREER -> copy(career = value)
    CardField.INTERESTS -> copy(interests = value)
}

@Composable
private fun FieldRow(
    field: CardField,
    value: String,
    public: Boolean,
    enabled: Boolean,
    onValue: (String) -> Unit,
    onPublic: (Boolean) -> Unit,
) {
    val long = field == CardField.CAREER || field == CardField.INTERESTS
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedTextField(
            value = value,
            onValueChange = onValue,
            label = { Text(if (field == CardField.PHONES) "전화번호(여러 개는 쉼표로)" else field.label) },
            singleLine = !long,
            minLines = if (long) 2 else 1,
            enabled = enabled,
            modifier = Modifier.weight(1f),
        )
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Switch(checked = public, onCheckedChange = onPublic, enabled = enabled)
            Text(if (public) "공개" else "비공개", style = MaterialTheme.typography.labelSmall)
        }
    }
}

@Composable
private fun QrBlock(link: String, publicPhoto: ByteArray?) {
    val modules = remember(link) { qrModules(link) }
    Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
        // 상대가 웹 명함에서 보게 될 사진(공개한 경우만)
        if (publicPhoto != null) {
            PhotoAvatar(publicPhoto, 56.dp)
            Text("상대에게 이 사진이 함께 보입니다.", style = MaterialTheme.typography.bodySmall)
        }
        Canvas(Modifier.widthIn(max = 260.dp).fillMaxWidth().aspectRatio(1f).background(Color.White)) {
            val cell = size.width / modules.size
            modules.forEachIndexed { y, row ->
                row.forEachIndexed { x, dark ->
                    if (dark) drawRect(Color.Black, Offset(x * cell, y * cell), Size(cell + 0.5f, cell + 0.5f))
                }
            }
        }
        Text("상대가 인연노트의 [QR 읽기]로 읽거나, 폰 카메라로 읽어 웹 명함을 엽니다.", style = MaterialTheme.typography.bodySmall)
    }
}

@Composable
private fun NfcSendHint() {
    val context = LocalContext.current
    val state = remember { nfcState(context) }
    val canSend = remember { canSendByNfc(context) }
    val text = when {
        state == NfcState.MISSING -> "이 폰에는 NFC가 없습니다. QR이나 링크로 주세요."
        !canSend -> "이 폰은 NFC로 명함을 줄 수 없습니다(카드 흉내 미지원). QR이나 링크로 주세요."
        state == NfcState.OFF -> "NFC가 꺼져 있습니다. 켜면 상대가 [교환] 탭의 [NFC로 받기]를 누르고 폰 뒤를 맞대 받을 수 있습니다."
        else -> "NFC: 이 화면을 연 채로, 상대가 [교환] 탭의 [NFC로 받기]를 누른 폰과 뒤를 맞대면 명함 주소가 넘어갑니다."
    }
    Text(text, style = MaterialTheme.typography.bodySmall)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CardPreviewScreen(
    viewModel: PreviewViewModel,
    onBack: () -> Unit,
    onMyCard: () -> Unit,
    onOpenCard: (String) -> Unit = {},
    holdNfcReading: Boolean = false,
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { viewModel.load() }
    // NFC로 읽고 넘어온 경우, 이 화면이 보이는 동안 읽기 모드를 잡아 둔다(태그는 읽지 않는다).
    // 바로 놓으면 아직 맞대고 있는 상대 폰에 "비어있는 태그" 창이 뜬다.
    // 화면 전환 효과 동안 두 화면이 함께 있어 이 화면이 먼저 잡고 받기 화면이 나중에 놓는다
    val activity = LocalContext.current.findActivity()
    if (holdNfcReading && activity != null) {
        DisposableEffect(activity) {
            val hold = NfcReading.hold(activity, onUri = null)
            onDispose { hold?.let(NfcReading::release) }
        }
    }
    Scaffold(
        topBar = {
            TopAppBar(title = { Text("명함 보기") }, navigationIcon = { TextButton(onClick = onBack) { Text("뒤로") } })
        },
    ) { padding ->
        Column(
            Modifier.padding(padding).verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            if (state.loading) CircularProgressIndicator()
            state.preview?.let { preview ->
                CardBox(preview.card, state.photo)
                when {
                    preview.isMe -> Text("내 명함입니다.")
                    state.exchangedCardId != null -> {
                        Text("교환을 마쳤습니다. 서로의 명함 목록에 저장했습니다.")
                        val cardId = state.exchangedCardId.orEmpty()
                        Button(onClick = { onOpenCard(cardId) }) { Text("받은 명함 보기") }
                    }
                    state.sent && state.waitingPeer -> {
                        Text("교환 요청을 보냈습니다. 상대도 [교환 요청]을 누르면 바로 서로의 명함 목록에 저장됩니다.")
                        CircularProgressIndicator()
                    }
                    state.sent -> Text("교환 요청을 보냈습니다. 상대가 승인하면 서로의 명함 목록에 들어갑니다.")
                    else -> {
                        Text(
                            "[교환 요청]을 누르면 내 전자명함의 공개 칸이 상대에게 함께 갑니다. 상대가 승인하면 서로의 명함 목록에 저장됩니다.",
                            style = MaterialTheme.typography.bodySmall,
                        )
                        Button(onClick = viewModel::request, enabled = !state.sending) { Text("교환 요청") }
                    }
                }
            }
            state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            if (state.needMyCard) Button(onClick = onMyCard) { Text("내 전자명함 만들기") }
            if (state.error != null && state.preview == null) TextButton(onClick = viewModel::load) { Text("다시 시도") }
        }
    }
}

@Composable
private fun CardBox(card: CardContent, photo: ByteArray? = null) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            // 사진이 없으면 이름 첫 글자 동그라미(메신저 프로필처럼)
            if (photo != null) PhotoAvatar(photo, 64.dp) else InitialAvatar(card.displayName, size = 64.dp)
            Text(card.displayName, style = MaterialTheme.typography.titleLarge)
            card.shownRows().filter { it.first != CardField.NAME.label }.forEach { (label, value) ->
                Text("$label: $value", style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun IncomingScreen(viewModel: IncomingViewModel, onBack: () -> Unit, onOpenCard: (String) -> Unit) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val snackbar = remember { SnackbarHostState() }
    LaunchedEffect(Unit) { viewModel.load() }
    LaunchedEffect(state.message) {
        state.message?.let {
            snackbar.showSnackbar(it)
            viewModel.messageShown()
        }
    }
    Scaffold(
        topBar = {
            TopAppBar(title = { Text("받은 교환 요청") }, navigationIcon = { TextButton(onClick = onBack) { Text("뒤로") } })
        },
        snackbarHost = { SnackbarHost(snackbar) },
    ) { padding ->
        LazyColumn(
            Modifier.padding(padding),
            contentPadding = PaddingValues(16.dp, 8.dp, 16.dp, 32.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            item { Text("승인하면 상대 명함이 내 명함 목록에, 내 공개 명함이 상대 명함 목록에 들어갑니다. 요청은 7일 뒤 사라집니다.", style = MaterialTheme.typography.bodySmall) }
            state.error?.let { item { Text(it, color = MaterialTheme.colorScheme.error) } }
            state.savedCardId?.let { id -> item { TextButton(onClick = { onOpenCard(id) }) { Text("방금 저장한 명함 보기") } } }
            if (state.loading) item { CircularProgressIndicator() }
            if (!state.loading && state.requests.isEmpty()) item { Text("받은 교환 요청이 없습니다.") }
            items(state.requests, key = { it.id }) { r ->
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    CardBox(r.requesterCard, state.photos[r.id])
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = { viewModel.approve(r.id) }, enabled = state.busyId == null) { Text("승인") }
                        OutlinedButton(onClick = { viewModel.reject(r.id) }, enabled = state.busyId == null) { Text("거절") }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun NfcReceiveScreen(
    apiBase: String,
    onBack: () -> Unit,
    onToken: (String) -> Unit,
    // 맞댈 때 상대에게 함께 보낼 내 웹 명함 주소를 불러온다. 내 전자명함이 없거나 못 불러오면 null(읽기만 한다)
    loadOwnLink: suspend () -> String? = { null },
) {
    val context = LocalContext.current
    var ownLink by remember { mutableStateOf<String?>(null) }
    // 내 주소를 다 불러온 뒤에 읽기 시작한다. 불러오는 중에 맞대면 상대에게 내 주소를 못 보내 한쪽만 받게 된다
    var ownLinkLoaded by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) {
        ownLink = loadOwnLink()
        ownLinkLoaded = true
    }
    val currentOwnLink by rememberUpdatedState(ownLink)
    var status by remember { mutableStateOf(nfcState(context)) }
    var wrong by remember { mutableStateOf(false) }
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { status = nfcState(context) }
    val activity = context.findActivity()
    // 이 화면이 보이는 동안 읽기 모드를 켠다. 읽기 모드에서는 이 폰의 NFC 카드 흉내가 꺼진다
    DisposableEffect(activity, status, ownLinkLoaded) {
        var hold: NfcReading.Hold? = null
        var handled = false // 폰을 대고 있는 동안 여러 번 읽혀도 미리보기는 한 번만 연다
        if (activity != null && status == NfcState.ON && ownLinkLoaded) {
            // 읽은 상대 주소가 이 앱 서버의 웹 명함일 때만 내 주소를 보낸다
            val ownFor = { theirs: String -> currentOwnLink.takeIf { WebCardLink.tokenOf(theirs, apiBase) != null } }
            hold = NfcReading.hold(activity, ownUri = ownFor) { uri ->
                val token = WebCardLink.tokenOf(uri, apiBase)
                activity.runOnUiThread {
                    when {
                        handled -> Unit
                        token != null -> { handled = true; onToken(token) }
                        else -> wrong = true
                    }
                }
            }
        }
        onDispose { hold?.let(NfcReading::release) }
    }
    Scaffold(
        topBar = {
            TopAppBar(title = { Text("NFC로 받기") }, navigationIcon = { TextButton(onClick = onBack) { Text("뒤로") } })
        },
    ) { padding ->
        Column(Modifier.padding(padding).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            when (status) {
                NfcState.MISSING -> Text("이 폰에는 NFC가 없습니다. [QR 읽기]를 써 주세요.")
                NfcState.OFF -> Text("NFC가 꺼져 있습니다. 폰 설정에서 NFC를 켜고 돌아와 주세요.")
                NfcState.ON -> {
                    Text("상대 폰에서 [교환] 탭의 [내 명함 열기]를 눌러 달라고 한 뒤, 두 폰의 뒤를 맞대 주세요.")
                    CircularProgressIndicator()
                }
            }
            if (wrong) Text("인연노트의 명함이 아닌 NFC를 읽었습니다.", color = MaterialTheme.colorScheme.error)
        }
    }
}
