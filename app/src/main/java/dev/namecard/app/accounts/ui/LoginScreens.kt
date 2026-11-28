package dev.namecard.app.accounts.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dev.namecard.app.accounts.domain.GoogleIdTokenSource

// 표현 계층: 로그인 화면과 계정(로그아웃, 계정 삭제) 화면.

/** googleSource: 화면이 붙은 Activity 위에 구글 계정 선택 창을 띄우는 공급자. */
@Composable
fun LoginScreen(viewModel: LoginViewModel, googleSource: GoogleIdTokenSource) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    Scaffold { padding ->
        Column(
            Modifier.padding(padding).fillMaxSize().padding(24.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp, Alignment.CenterVertically),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text("명함 앱", style = MaterialTheme.typography.headlineMedium)
            Text("구글 계정으로 로그인하면 명함이 서버에 저장되어 폰을 바꿔도 남습니다.")
            if (state.busy) {
                CircularProgressIndicator()
            } else {
                Button(onClick = { viewModel.signIn(googleSource) }) { Text("구글 계정으로 로그인") }
            }
            state.error?.let { message ->
                Text(message, color = MaterialTheme.colorScheme.error)
                TextButton(onClick = viewModel::dismissError) { Text("닫기") }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AccountScreen(viewModel: AccountViewModel, onBack: () -> Unit) {
    val session by viewModel.session.collectAsStateWithLifecycle()
    val busy by viewModel.busy.collectAsStateWithLifecycle()
    val state by viewModel.state.collectAsStateWithLifecycle()
    var confirmDelete by rememberSaveable { mutableStateOf(false) }
    Scaffold(
        topBar = {
            TopAppBar(title = { Text("계정") }, navigationIcon = { TextButton(onClick = onBack) { Text("뒤로") } })
        },
    ) { padding ->
        Column(
            Modifier.padding(padding).verticalScroll(rememberScrollState()).padding(24.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Text(session?.displayName?.ifBlank { null }?.let { "$it 님으로 로그인했습니다" } ?: "로그인했습니다")
            OutlinedButton(onClick = viewModel::logout, enabled = !busy) { Text("로그아웃") }
            HorizontalDivider()
            Text("계정 삭제", style = MaterialTheme.typography.titleMedium)
            Text("계정과 서버에 저장한 모든 기록을 지웁니다. 되돌릴 수 없습니다.", style = MaterialTheme.typography.bodyMedium)
            if (state.deleting) {
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                    CircularProgressIndicator()
                    Text("계정을 지우는 중입니다…")
                }
            } else {
                OutlinedButton(
                    onClick = { confirmDelete = true },
                    enabled = !busy,
                    colors = ButtonDefaults.outlinedButtonColors(contentColor = MaterialTheme.colorScheme.error),
                ) { Text("계정 삭제") }
            }
            state.deleteError?.let { message ->
                Text(message, color = MaterialTheme.colorScheme.error)
                TextButton(onClick = viewModel::dismissDeleteError) { Text("닫기") }
            }
        }
    }
    if (confirmDelete) {
        DeleteAccountDialog(
            onConfirm = {
                confirmDelete = false
                viewModel.deleteAccount()
            },
            onDismiss = { confirmDelete = false },
        )
    }
}

/** 계정 삭제 확인 창. 무엇이 지워지고 무엇이 남는지 알린다. */
@Composable
private fun DeleteAccountDialog(onConfirm: () -> Unit, onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("계정을 지울까요?") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("지우면 되돌릴 수 없습니다. 같은 구글 계정으로 다시 로그인하면 빈 새 계정이 만들어집니다.")
                Text("함께 지워지는 것", style = MaterialTheme.typography.titleSmall)
                Text(
                    listOf(
                        "① 명함과 메모",
                        "② 명함을 합친 기록",
                        "③ 회의 기록",
                        "④ 명함 촬영 인식 기록과 사용 횟수",
                        "⑤ 로그인 정보(다른 폰의 로그인도 끝납니다)",
                        "⑥ 이 폰에 남은 내보내기 임시 파일",
                    ).joinToString("\n"),
                )
                Text("지워지지 않고 남는 것", style = MaterialTheme.typography.titleSmall)
                Text(
                    listOf(
                        "① 폰 캘린더에 쓴 회의 일정. 캘린더 앱에서 직접 지워 주세요.",
                        "② 내보내기로 저장하거나 다른 앱으로 보낸 파일",
                    ).joinToString("\n"),
                )
            }
        },
        confirmButton = {
            TextButton(onClick = onConfirm) { Text("계정 삭제", color = MaterialTheme.colorScheme.error) }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
    )
}
