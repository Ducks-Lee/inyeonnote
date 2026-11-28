package dev.namecard.app.exchange.ui

import android.widget.Toast
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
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
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dev.namecard.app.exchange.data.NfcShare
import dev.namecard.app.exchange.data.NfcState
import dev.namecard.app.exchange.data.canSendByNfc
import dev.namecard.app.exchange.data.nfcState
import dev.namecard.app.exchange.data.qrModules
import dev.namecard.app.exchange.data.scanQr
import dev.namecard.app.exchange.data.startNfcReading
import dev.namecard.app.exchange.data.stopNfcReading
import dev.namecard.app.exchange.domain.CardContent
import dev.namecard.app.exchange.domain.CardField
import dev.namecard.app.exchange.domain.WebCardLink
import dev.namecard.app.shared.findActivity
import dev.namecard.app.shared.shareText

// 화면 계층: 명함 목록 위 교환 줄, 내 전자명함(편집, 공개 칸, QR, 링크 새로 만들기, NFC로 주기),
// 웹 명함 미리보기와 [교환 요청], 받은 교환 요청(승인, 거절), NFC로 받기.

/** 명함 목록 위에 붙는 교환 줄. 받은 요청이 있으면 "받은 교환 요청 N건"을 먼저 보인다. */
@Composable
fun ExchangeBar(
    badge: ExchangeBadgeViewModel,
    apiBase: String,
    onMyCard: () -> Unit,
    onIncoming: () -> Unit,
    onNfc: () -> Unit,
    onToken: (String) -> Unit,
) {
    val count by badge.count.collectAsStateWithLifecycle()
    // 앱을 열거나 목록으로 돌아올 때마다 다시 센다(푸시 알림 대신)
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { badge.refresh() }
    val context = LocalContext.current
    Column(Modifier.fillMaxWidth().padding(bottom = 4.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        if (count > 0) {
            Button(onClick = onIncoming, modifier = Modifier.fillMaxWidth()) { Text("받은 교환 요청 ${count}건") }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("명함 교환", style = MaterialTheme.typography.labelLarge)
            OutlinedButton(onClick = onMyCard, contentPadding = PaddingValues(horizontal = 10.dp)) { Text("내 명함") }
            OutlinedButton(
                onClick = {
                    scanQr(
                        context,
                        onText = { text ->
                            val token = WebCardLink.tokenOf(text, apiBase)
                            if (token == null) {
                                Toast.makeText(context, "명함 앱의 명함 QR이 아닙니다", Toast.LENGTH_SHORT).show()
                            } else {
                                onToken(token)
                            }
                        },
                        onCancel = {},
                        onError = { Toast.makeText(context, it, Toast.LENGTH_LONG).show() },
                    )
                },
                contentPadding = PaddingValues(horizontal = 10.dp),
            ) { Text("QR 읽기") }
            OutlinedButton(onClick = onNfc, contentPadding = PaddingValues(horizontal = 10.dp)) { Text("NFC 받기") }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MyCardScreen(viewModel: MyCardViewModel, onBack: () -> Unit) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val snackbar = remember { SnackbarHostState() }
    val context = LocalContext.current
    var confirmRenew by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { viewModel.load() }
    LaunchedEffect(state.message) {
        state.message?.let {
            snackbar.showSnackbar(it)
            viewModel.messageShown()
        }
    }
    // 이 화면이 앞에 보이는 동안에만 NFC로 웹 명함 주소를 내보낸다. 홈 버튼 등으로 가려지면 바로 지운다
    val link = state.webLink
    LifecycleResumeEffect(link) {
        NfcShare.uri = link
        onPauseOrDispose { NfcShare.uri = null }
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
            if (link != null && !state.dirty) {
                item { QrBlock(link) }
                item {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = { shareText(context, link, "내 명함 링크 보내기") }) { Text("링크 보내기") }
                        OutlinedButton(onClick = { confirmRenew = true }, enabled = state.canSave) { Text("링크 새로 만들기") }
                    }
                }
                item { NfcSendHint() }
            } else if (link != null) {
                item { Text("고친 내용을 저장하면 QR이 다시 보입니다.", style = MaterialTheme.typography.bodySmall) }
            } else if (!state.loading) {
                item { Text("내 명함을 저장하면 QR과 링크가 생깁니다. 처음에는 이름, 회사, 직함만 공개합니다.") }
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
                    enabled = state.loaded && !state.saving,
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
private fun QrBlock(link: String) {
    val modules = remember(link) { qrModules(link) }
    Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
        Canvas(Modifier.widthIn(max = 260.dp).fillMaxWidth().aspectRatio(1f).background(Color.White)) {
            val cell = size.width / modules.size
            modules.forEachIndexed { y, row ->
                row.forEachIndexed { x, dark ->
                    if (dark) drawRect(Color.Black, Offset(x * cell, y * cell), Size(cell + 0.5f, cell + 0.5f))
                }
            }
        }
        Text("상대가 명함 앱의 [QR 읽기]로 읽거나, 폰 카메라로 읽어 웹 명함을 엽니다.", style = MaterialTheme.typography.bodySmall)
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
        state == NfcState.OFF -> "NFC가 꺼져 있습니다. 켜면 상대가 [NFC 받기]를 누르고 폰 뒤를 맞대 받을 수 있습니다."
        else -> "NFC: 이 화면을 연 채로, 상대가 [NFC 받기]를 누른 폰과 뒤를 맞대면 명함 주소가 넘어갑니다."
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
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { viewModel.load() }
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
                CardBox(preview.card)
                when {
                    preview.isMe -> Text("내 명함입니다.")
                    state.exchangedCardId != null -> {
                        Text("교환을 마쳤습니다. 상대가 먼저 교환을 요청해 두어 서로의 명함 목록에 바로 저장했습니다.")
                        val cardId = state.exchangedCardId.orEmpty()
                        Button(onClick = { onOpenCard(cardId) }) { Text("받은 명함 보기") }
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
private fun CardBox(card: CardContent) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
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
                    CardBox(r.requesterCard)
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
fun NfcReceiveScreen(apiBase: String, onBack: () -> Unit, onToken: (String) -> Unit) {
    val context = LocalContext.current
    var status by remember { mutableStateOf(nfcState(context)) }
    var wrong by remember { mutableStateOf(false) }
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { status = nfcState(context) }
    val activity = context.findActivity()
    // 이 화면이 보이는 동안 읽기 모드를 켠다. 읽기 모드에서는 이 폰의 NFC 카드 흉내가 꺼진다
    DisposableEffect(activity, status) {
        var started = false
        var handled = false // 폰을 대고 있는 동안 여러 번 읽혀도 미리보기는 한 번만 연다
        if (activity != null && status == NfcState.ON) {
            started = startNfcReading(activity) { uri ->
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
        onDispose { if (started) stopNfcReading(activity!!) }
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
                    Text("상대 폰에서 [내 명함] 화면을 열어 달라고 한 뒤, 두 폰의 뒤를 맞대 주세요.")
                    CircularProgressIndicator()
                }
            }
            if (wrong) Text("명함 앱의 명함이 아닌 NFC를 읽었습니다.", color = MaterialTheme.colorScheme.error)
        }
    }
}
