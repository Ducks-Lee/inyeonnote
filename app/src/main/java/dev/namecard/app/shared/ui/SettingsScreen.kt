package dev.namecard.app.shared.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp

// 표현 계층(공통): [설정] 화면. 명함 목록 위쪽 톱니바퀴 버튼으로 들어온다.
// 기능 모듈을 직접 부르지 않는다. 내보내기와 계정 화면 이동은 부르는 쪽(MainActivity)이 넘겨 준다.

/** 설정 화면의 줄. 보이는 순서대로 둔다. */
enum class SettingsItem(val label: String) {
    THEME_MODE("화면 모드"),
    EXPORT("파일로 내보내기"),
    ACCOUNT("계정"),
}

/** 줄 이름 아래 작게 보일 설명. 화면 모드는 지금 고른 값을 보여 준다. */
fun SettingsItem.summary(themeMode: ThemeMode): String = when (this) {
    SettingsItem.THEME_MODE -> themeMode.label
    SettingsItem.EXPORT -> "명함 목록을 파일로 저장하거나 다른 앱으로 보냅니다"
    SettingsItem.ACCOUNT -> "로그아웃, 계정 삭제"
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(
    themeMode: ThemeMode,
    onThemeMode: (ThemeMode) -> Unit,
    onExport: () -> Unit,
    onAccount: () -> Unit,
    onBack: () -> Unit,
    snackbar: SnackbarHostState,
) {
    var showThemeMode by rememberSaveable { mutableStateOf(false) }
    if (showThemeMode) {
        ThemeModeDialog(
            current = themeMode,
            onSelect = { onThemeMode(it); showThemeMode = false },
            onDismiss = { showThemeMode = false },
        )
    }
    Scaffold(
        topBar = {
            TopAppBar(title = { Text("설정") }, navigationIcon = { TextButton(onClick = onBack) { Text("뒤로") } })
        },
        snackbarHost = { SnackbarHost(snackbar) },
    ) { padding ->
        Column(Modifier.padding(padding).fillMaxSize().verticalScroll(rememberScrollState())) {
            SettingsItem.entries.forEach { item ->
                val onClick = when (item) {
                    SettingsItem.THEME_MODE -> { { showThemeMode = true } }
                    SettingsItem.EXPORT -> onExport
                    SettingsItem.ACCOUNT -> onAccount
                }
                Column(
                    Modifier
                        .fillMaxWidth()
                        .clickable(role = Role.Button, onClick = onClick)
                        .padding(horizontal = 24.dp, vertical = 16.dp),
                ) {
                    Text(item.label, style = MaterialTheme.typography.bodyLarge)
                    Text(
                        item.summary(themeMode),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                HorizontalDivider()
            }
        }
    }
}
