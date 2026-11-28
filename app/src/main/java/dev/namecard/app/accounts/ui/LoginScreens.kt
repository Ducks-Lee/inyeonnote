package dev.namecard.app.accounts.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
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

// 표현 계층: 로그인 화면과 계정(로그아웃) 화면.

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
    Scaffold(
        topBar = {
            TopAppBar(title = { Text("계정") }, navigationIcon = { TextButton(onClick = onBack) { Text("뒤로") } })
        },
    ) { padding ->
        Column(Modifier.padding(padding).padding(24.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
            Text(session?.displayName?.ifBlank { null }?.let { "$it 님으로 로그인했습니다" } ?: "로그인했습니다")
            OutlinedButton(onClick = viewModel::logout, enabled = !busy) { Text("로그아웃") }
        }
    }
}
