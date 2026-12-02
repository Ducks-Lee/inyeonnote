package dev.namecard.app.cards.ui

import androidx.compose.runtime.Composable
import dev.namecard.app.shared.ui.CardScanPanel

// 화면 계층: [명함 추가] 화면의 명함 촬영 칸. 버튼과 읽는 중·실패 표시는 공용 부품(shared/ui/CardScanPanel.kt)이 그린다.

@Composable
internal fun CardScanSection(state: CardEditState, onImage: (String) -> Unit, onRetry: () -> Unit) {
    CardScanPanel(
        hint = "명함을 찍으면 칸을 채워 드립니다. 펜으로 적은 글씨는 손글씨 메모로 들어갑니다.",
        scanning = state.scanning,
        enabled = state.editable,
        error = state.scanError,
        canRetry = state.canRetryScan,
        onImage = onImage,
        onRetry = onRetry,
    )
}
