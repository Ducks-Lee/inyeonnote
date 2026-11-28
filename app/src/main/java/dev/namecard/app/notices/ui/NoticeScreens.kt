package dev.namecard.app.notices.ui

import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ClipboardManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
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
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dev.namecard.app.notices.domain.pickKakaoChatTarget
import dev.namecard.app.notices.domain.NOTICE_MAX_LENGTH
import dev.namecard.app.notices.domain.NoticeChannel
import dev.namecard.app.notices.domain.NoticeRecipient
import dev.namecard.app.notices.domain.NoticeSession

// 화면 계층: 공지 화면. 앱이 직접 보내지 않고 문자 앱이나 카카오톡을 열어 준다.

private const val KAKAO_PACKAGE = "com.kakao.talk"

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun NoticeScreen(viewModel: NoticeViewModel, onBack: () -> Unit) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    var confirmDiscard by rememberSaveable { mutableStateOf(false) }
    val snackbar = remember { SnackbarHostState() }
    LaunchedEffect(state.message) {
        state.message?.let {
            snackbar.showSnackbar(it)
            viewModel.messageShown()
        }
    }

    // 단계 안에서 뒤로: 보내기 단계에서 돌아가면 보낸 사람 체크가 사라지므로 먼저 묻는다
    fun goBack() = when {
        state.finishing -> Unit // 기록을 남기는 중에는 나가지 않는다
        state.step == NoticeStep.PICK -> onBack()
        state.step == NoticeStep.SEND && state.hasProgress -> confirmDiscard = true
        else -> viewModel.back()
    }
    BackHandler(enabled = state.step != NoticeStep.PICK || state.finishing) { goBack() }
    // [끝내기]로 보낸 사람을 공지 기록으로 남긴 뒤 닫는다
    LaunchedEffect(state.finished) { if (state.finished) onBack() }

    if (confirmDiscard) {
        AlertDialog(
            onDismissRequest = { confirmDiscard = false },
            title = { Text("글 쓰기로 돌아갈까요?") },
            text = { Text("돌아가면 지금까지 보낸 사람 체크가 사라집니다.") },
            confirmButton = { TextButton(onClick = { confirmDiscard = false; viewModel.back() }) { Text("돌아가기") } },
            dismissButton = { TextButton(onClick = { confirmDiscard = false }) { Text("계속 보내기") } },
        )
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Text(
                        when (state.step) {
                            NoticeStep.PICK -> "공지: 받을 사람 고르기"
                            NoticeStep.WRITE -> "공지: 글 쓰기"
                            NoticeStep.SEND -> "공지: 보내기"
                        },
                    )
                },
                navigationIcon = { TextButton(onClick = ::goBack) { Text("뒤로") } },
                actions = {
                    when (state.step) {
                        NoticeStep.PICK -> TextButton(onClick = viewModel::toWrite) { Text("다음") }
                        NoticeStep.WRITE -> TextButton(onClick = viewModel::start) { Text("다음") }
                        NoticeStep.SEND -> TextButton(onClick = viewModel::finish, enabled = !state.finishing) { Text("끝내기") }
                    }
                },
            )
        },
        snackbarHost = { SnackbarHost(snackbar) },
    ) { padding ->
        Column(Modifier.padding(padding).imePadding()) {
            state.problem?.let {
                Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(16.dp, 8.dp))
            }
            when (state.step) {
                NoticeStep.PICK -> PickStep(state, viewModel)
                NoticeStep.WRITE -> WriteStep(state, viewModel)
                NoticeStep.SEND -> state.session?.let { SendStep(it, viewModel) }
            }
        }
    }
}

@Composable
private fun PickStep(state: NoticeState, viewModel: NoticeViewModel) {
    LazyColumn(
        contentPadding = PaddingValues(16.dp, 8.dp, 16.dp, 32.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        item {
            Text("${state.selected.size}명 골랐습니다.", style = MaterialTheme.typography.titleSmall)
        }
        item {
            OutlinedTextField(
                value = state.query,
                onValueChange = viewModel::changeQuery,
                label = { Text("이름, 회사, 전화번호로 찾기") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
        }
        // 관계 분류로 한 번에 고르기. 고른 뒤 한 명씩 더하거나 뺄 수 있다
        if (state.groups.isNotEmpty()) {
            item {
                Text("분류로 더하기", style = MaterialTheme.typography.titleSmall)
                Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    state.groups.forEach { g ->
                        AssistChip(onClick = { viewModel.addGroup(g.id) }, label = { Text("${g.label} (${g.cardIds.size})") })
                    }
                }
            }
        }
        when {
            state.loading && state.cards.isEmpty() -> item { CircularProgressIndicator() }
            state.error != null && state.cards.isEmpty() -> item {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("명함을 불러오지 못했습니다: ${state.error}", color = MaterialTheme.colorScheme.error)
                    Button(onClick = viewModel::refresh) { Text("다시 시도") }
                }
            }
            state.cards.isEmpty() -> item { Text("등록된 명함이 없습니다. 먼저 명함을 추가해 주세요.") }
            state.visibleCards.isEmpty() -> item { Text("찾는 명함이 없습니다.") }
            else -> items(state.visibleCards, key = { it.id }) { card ->
                val checked = card.id in state.selected
                Row(
                    Modifier.fillMaxWidth().clickable { viewModel.toggle(card.id) }.padding(vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Checkbox(checked = checked, onCheckedChange = { viewModel.toggle(card.id) })
                    Column {
                        Text(card.fields.displayName, style = MaterialTheme.typography.bodyLarge)
                        val sub = listOf(card.fields.company, card.fields.phones.firstOrNull().orEmpty())
                            .filter { it.isNotBlank() && it != card.fields.displayName }
                            .joinToString(" · ")
                        if (sub.isNotEmpty()) Text(sub, style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
    }
}

@Composable
private fun WriteStep(state: NoticeState, viewModel: NoticeViewModel) {
    Column(
        Modifier.padding(16.dp).verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text("받을 사람: " + state.selectedCards.joinToString(", ") { it.fields.nameWithCompany })
        OutlinedTextField(
            value = state.text,
            onValueChange = viewModel::changeText,
            label = { Text("보낼 글") },
            supportingText = { Text("${state.text.trim().length}/$NOTICE_MAX_LENGTH") },
            isError = state.text.trim().length > NOTICE_MAX_LENGTH,
            minLines = 5,
            modifier = Modifier.fillMaxWidth(),
        )
        Text("보내는 방법", style = MaterialTheme.typography.titleSmall)
        ChannelOption(
            label = "문자",
            description = "한 명씩 문자 앱을 열어 드립니다. 보내기는 문자 앱에서 직접 누릅니다.",
            selected = state.channel == NoticeChannel.SMS,
        ) { viewModel.chooseChannel(NoticeChannel.SMS) }
        ChannelOption(
            label = "카카오톡",
            description = "카카오톡 공유 화면으로 넘깁니다. 받을 사람은 카카오톡에서 직접 고릅니다.",
            selected = state.channel == NoticeChannel.KAKAO,
        ) { viewModel.chooseChannel(NoticeChannel.KAKAO) }
    }
}

@Composable
private fun ChannelOption(label: String, description: String, selected: Boolean, onSelect: () -> Unit) {
    Row(Modifier.fillMaxWidth().selectable(selected = selected, onClick = onSelect), verticalAlignment = Alignment.CenterVertically) {
        RadioButton(selected = selected, onClick = onSelect)
        Column {
            Text(label)
            Text(description, style = MaterialTheme.typography.bodySmall)
        }
    }
}

@Composable
private fun SendStep(session: NoticeSession, viewModel: NoticeViewModel) {
    val context = LocalContext.current
    // 문자 앱이나 카카오톡에서 돌아오면 결과를 받는다. 보냈는지는 앱이 알 수 없어 사용자에게 묻는다
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { viewModel.returned() }

    session.askingRecipient?.let { recipient ->
        AlertDialog(
            onDismissRequest = {},
            title = { Text("문자를 보냈나요?") },
            text = { Text("${recipient.name}에게 문자를 보냈는지 알려 주세요.") },
            confirmButton = { TextButton(onClick = { viewModel.answer(true) }) { Text("보냈어요") } },
            dismissButton = { TextButton(onClick = { viewModel.answer(false) }) { Text("안 보냈어요") } },
        )
    }

    LazyColumn(
        contentPadding = PaddingValues(16.dp, 8.dp, 16.dp, 32.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        item {
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("보낼 글", style = MaterialTheme.typography.labelMedium)
                    Text(session.text)
                }
            }
        }
        item { Text(session.progressText, style = MaterialTheme.typography.titleSmall) }
        when (session.channel) {
            NoticeChannel.SMS -> {
                item {
                    val next = session.nextSms
                    if (next != null) {
                        Button(onClick = {
                            viewModel.smsOpened(next.cardId)
                            if (!openSms(next, session.text) { launcher.launch(it) }) viewModel.smsOpenFailed(next.cardId)
                        }) { Text("${next.name}에게 문자 보내기") }
                    } else if (session.pending == null && session.asking == null) {
                        Text("문자 앱을 모두 열어 드렸습니다. 보내지 못한 사람은 아래에서 체크를 바꿀 수 있습니다.")
                    }
                }
                items(session.smsReachable, key = { it.cardId }) { recipient ->
                    SentRow(recipient, session, viewModel)
                }
                if (session.smsUnreachable.isNotEmpty()) {
                    item {
                        Text(
                            "휴대폰 번호가 없어 문자로 보낼 수 없는 사람: " + session.smsUnreachable.joinToString(", ") { it.name },
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.error,
                        )
                    }
                }
            }
            NoticeChannel.KAKAO -> {
                item {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("카카오톡에서 아래 사람들을 직접 골라 주세요. 버튼을 누르면 이름 목록을 복사해 둡니다.")
                        Card(Modifier.fillMaxWidth()) {
                            Text(session.kakaoNames, Modifier.padding(12.dp))
                        }
                        Button(onClick = {
                            copyNames(context, session.kakaoNames)
                            viewModel.kakaoOpened()
                            when (openKakao(context, session.text) { launcher.launch(it) }) {
                                KakaoOpen.OPENED -> Unit
                                KakaoOpen.CHOOSER -> viewModel.kakaoMissing()
                                KakaoOpen.FAILED -> viewModel.shareFailed()
                            }
                        }) { Text(if (session.kakaoOpened) "카카오톡 다시 열기" else "이름 목록 복사하고 카카오톡 열기") }
                        if (session.kakaoOpened) Text("보낸 사람을 아래에서 체크해 주세요.")
                    }
                }
                items(session.recipients, key = { it.cardId }) { recipient ->
                    SentRow(recipient, session, viewModel)
                }
            }
        }
    }
}

@Composable
private fun SentRow(recipient: NoticeRecipient, session: NoticeSession, viewModel: NoticeViewModel) {
    Row(
        Modifier.fillMaxWidth().clickable { viewModel.toggleSent(recipient.cardId) },
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Checkbox(checked = recipient.cardId in session.sent, onCheckedChange = { viewModel.toggleSent(recipient.cardId) })
        Column {
            Text(recipient.name)
            Text(
                if (recipient.cardId in session.sent) "보냄" else "아직 보내지 않음",
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}

/** 문자 앱을 받는 사람과 글이 채워진 채로 연다. 열 수 없으면 false. */
private fun openSms(recipient: NoticeRecipient, text: String, launch: (Intent) -> Unit): Boolean {
    val number = recipient.smsNumber ?: return false
    val intent = Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:" + Uri.encode(number))).putExtra("sms_body", text)
    return try {
        launch(intent)
        true
    } catch (e: ActivityNotFoundException) {
        false
    }
}

private enum class KakaoOpen { OPENED, CHOOSER, FAILED }

/** 카카오톡 공유 화면을 연다. 카카오톡이 없으면 다른 앱을 고르는 화면을 연다. */
private fun openKakao(context: Context, text: String, launch: (Intent) -> Unit): KakaoOpen {
    val send = Intent(Intent.ACTION_SEND).apply {
        type = "text/plain"
        putExtra(Intent.EXTRA_TEXT, text)
    }
    return try {
        launch(kakaoChatIntent(context, send))
        KakaoOpen.OPENED
    } catch (e: ActivityNotFoundException) {
        try {
            launch(Intent.createChooser(send, "공지 보내기"))
            KakaoOpen.CHOOSER
        } catch (e: ActivityNotFoundException) {
            KakaoOpen.FAILED
        }
    }
}

/** 카카오톡의 대화방 공유 화면을 바로 여는 요청. 하나로 정해지지 않으면 카카오톡에 맡겨 고르는 창이 뜬다. */
private fun kakaoChatIntent(context: Context, send: Intent): Intent {
    val kakaoSend = Intent(send).setPackage(KAKAO_PACKAGE)
    val names = try {
        context.packageManager.queryIntentActivities(kakaoSend, 0).map { it.activityInfo.name }
    } catch (e: RuntimeException) {
        emptyList()
    }
    val target = pickKakaoChatTarget(names) ?: return kakaoSend
    return kakaoSend.setComponent(ComponentName(KAKAO_PACKAGE, target))
}

private fun copyNames(context: Context, names: String) {
    val clipboard = context.getSystemService(ClipboardManager::class.java) ?: return
    clipboard.setPrimaryClip(ClipData.newPlainText("공지 받을 사람", names))
}
