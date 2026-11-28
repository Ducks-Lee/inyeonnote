package dev.namecard.app.shared

import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable

// 화면 계층(공용): 편집 화면에서 고친 내용이 있는데 나가려 할 때 묻는 창. 명함 편집과 회의 편집이 함께 쓴다.

@Composable
fun LeaveWithoutSavingDialog(onLeave: () -> Unit, onStay: () -> Unit) {
    AlertDialog(
        onDismissRequest = onStay,
        title = { Text("저장하지 않고 나갈까요?") },
        text = { Text("고친 내용은 저장되지 않고 사라집니다.") },
        confirmButton = { TextButton(onClick = onLeave) { Text("나가기") } },
        dismissButton = { TextButton(onClick = onStay) { Text("계속 쓰기") } },
    )
}
