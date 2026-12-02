package dev.namecard.app.shared.ui

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.PathBuilder
import androidx.compose.ui.graphics.vector.path
import androidx.compose.ui.unit.dp

// 표현 계층(공통): 아래 탭과 위쪽 막대의 아이콘. 아이콘 라이브러리를 더하지 않으려고 선으로 직접 그린다(24x24 격자).
// 색은 Icon이 덮어 칠하므로 여기서는 검정으로 그린다.

private fun lineIcon(name: String, draw: PathBuilder.() -> Unit): ImageVector =
    ImageVector.Builder(name, 24.dp, 24.dp, 24f, 24f).apply {
        path(
            stroke = SolidColor(Color.Black),
            strokeLineWidth = 1.8f,
            strokeLineCap = StrokeCap.Round,
            strokeLineJoin = StrokeJoin.Round,
            pathBuilder = draw,
        )
    }.build()

private fun PathBuilder.roundRect(left: Float, top: Float, right: Float, bottom: Float, r: Float) {
    moveTo(left + r, top)
    lineTo(right - r, top)
    arcTo(r, r, 0f, false, true, right, top + r)
    lineTo(right, bottom - r)
    arcTo(r, r, 0f, false, true, right - r, bottom)
    lineTo(left + r, bottom)
    arcTo(r, r, 0f, false, true, left, bottom - r)
    lineTo(left, top + r)
    arcTo(r, r, 0f, false, true, left + r, top)
    close()
}

private fun PathBuilder.circle(cx: Float, cy: Float, r: Float) {
    moveTo(cx - r, cy)
    arcTo(r, r, 0f, true, true, cx + r, cy)
    arcTo(r, r, 0f, true, true, cx - r, cy)
    close()
}

object TabIcons {
    /** 명함: 사람 얼굴과 글줄이 있는 카드 */
    val Card: ImageVector = lineIcon("card") {
        roundRect(3f, 5f, 21f, 19f, 3f)
        circle(8.5f, 10.5f, 2f)
        moveTo(5.5f, 16f); arcTo(3f, 3f, 0f, false, true, 11.5f, 16f)
        moveTo(14f, 10f); lineTo(18f, 10f)
        moveTo(14f, 14f); lineTo(18f, 14f)
    }

    /** 교환: 서로 반대로 가는 두 화살표 */
    val Exchange: ImageVector = lineIcon("exchange") {
        moveTo(4f, 8f); lineTo(19f, 8f)
        moveTo(15.5f, 4.5f); lineTo(19f, 8f); lineTo(15.5f, 11.5f)
        moveTo(20f, 16f); lineTo(5f, 16f)
        moveTo(8.5f, 12.5f); lineTo(5f, 16f); lineTo(8.5f, 19.5f)
    }

    /** 회의: 달력 */
    val Meeting: ImageVector = lineIcon("meeting") {
        roundRect(3.5f, 5f, 20.5f, 20f, 3f)
        moveTo(3.5f, 10f); lineTo(20.5f, 10f)
        moveTo(8f, 3f); lineTo(8f, 7f)
        moveTo(16f, 3f); lineTo(16f, 7f)
        moveTo(8f, 14f); lineTo(8.01f, 14f)
        moveTo(12f, 14f); lineTo(12.01f, 14f)
        moveTo(16f, 14f); lineTo(16.01f, 14f)
    }

    /** 인맥: 두 사람 */
    val People: ImageVector = lineIcon("people") {
        circle(9f, 8.5f, 3f)
        moveTo(3.5f, 19f); arcTo(5.5f, 5.5f, 0f, false, true, 14.5f, 19f)
        moveTo(15.5f, 5.8f); arcTo(2.8f, 2.8f, 0f, false, true, 15.5f, 11.2f)
        moveTo(17f, 14.3f); arcTo(5f, 5f, 0f, false, true, 20.5f, 19f)
    }

    /** 설정: 톱니바퀴(이 8개)와 가운데 구멍. 명함 목록 위쪽 막대에 쓴다 */
    val Settings: ImageVector = lineIcon("settings") {
        gear(12f, 12f, outer = 9.5f, inner = 7f, teeth = 8)
        circle(12f, 12f, 3f)
    }
}

// 톱니 바깥 테두리. 이 하나는 바깥 반지름에서 (톱니 간격의 35%), 사이 골은 안쪽 반지름에서 그린다
private fun PathBuilder.gear(cx: Float, cy: Float, outer: Float, inner: Float, teeth: Int) {
    val step = 2 * Math.PI / teeth
    fun point(angle: Double, r: Float) = (cx + r * Math.cos(angle)).toFloat() to (cy + r * Math.sin(angle)).toFloat()
    for (i in 0 until teeth) {
        val base = i * step - Math.PI / 2
        val corners = listOf(
            point(base - step * 0.30, inner),
            point(base - step * 0.17, outer),
            point(base + step * 0.17, outer),
            point(base + step * 0.30, inner),
        )
        corners.forEachIndexed { index, (x, y) -> if (i == 0 && index == 0) moveTo(x, y) else lineTo(x, y) }
    }
    close()
}
