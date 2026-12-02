package dev.namecard.app.shared.ui

import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.RowScope
import androidx.compose.material3.ButtonColors
import androidx.compose.material3.ButtonDefaults
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier

// 표현 계층(공통): 앱의 주 버튼. 밝은 모드와 어두운 모드 모두 노란 바탕에 검은 글자.
// 테마의 주 색(primary)은 밝은 모드에서 검정 계열이라(글자 버튼, 입력 칸 테두리가 흰 바탕에서 읽히게),
// 채운 버튼만 여기서 노랑으로 칠한다. 화면 파일은 material3 Button 대신 이 함수를 import한다.

@Composable
fun yellowButtonColors(): ButtonColors = ButtonDefaults.buttonColors(
    containerColor = NamecardYellow,
    contentColor = NamecardInk,
)

@Composable
fun Button(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    colors: ButtonColors = yellowButtonColors(),
    contentPadding: PaddingValues = ButtonDefaults.ContentPadding,
    content: @Composable RowScope.() -> Unit,
) = androidx.compose.material3.Button(
    onClick = onClick,
    modifier = modifier,
    enabled = enabled,
    colors = colors,
    contentPadding = contentPadding,
    content = content,
)
