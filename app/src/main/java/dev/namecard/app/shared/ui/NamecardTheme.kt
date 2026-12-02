package dev.namecard.app.shared.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

// 표현 계층(공통): 앱 전체의 색, 모서리, 글자 모양.
// 메신저 앱처럼 깔끔하고 친근한 느낌: 흰 바탕(어두운 모드는 짙은 회색), 노란 강조색 하나, 둥근 모서리, 굵은 제목.
// 다른 회사의 상표 색을 그대로 쓰지 않도록 강조색은 따로 고른 노랑이다.

/** 강조색(노랑). 채운 버튼, 선택된 탭, 떠 있는 버튼에 쓴다. 위에 올리는 글자는 검정 계열로 대비를 맞춘다. */
val NamecardYellow = Color(0xFFFFD43B)
private val NamecardYellowSoft = Color(0xFFFFF3C4) // 노랑을 옅게 깐 바탕(선택 표시, 이름 첫 글자 동그라미)
/** 노란 바탕 위 글자와 본문 글자(검정 계열) */
val NamecardInk = Color(0xFF191919)
private val Ink = NamecardInk
private val InkSoft = Color(0xFF6B6B6B) // 보조 글자(회사, 직함)
private val Line = Color(0xFFECECEC) // 구분선, 입력 칸 테두리

// 밝은 모드의 주 색은 검정 계열이다. 주 색은 글자 버튼, 입력 칸 테두리, 체크 표시에도 쓰이는데
// 노랑이면 흰 바탕에서 읽히지 않는다. 노랑은 채운 버튼(Button.kt), 떠 있는 버튼, 선택된 탭 바탕에 쓴다.
private val LightColors = lightColorScheme(
    primary = Ink,
    onPrimary = Color.White,
    primaryContainer = NamecardYellow,
    onPrimaryContainer = Ink,
    secondary = Ink,
    onSecondary = Color.White,
    secondaryContainer = NamecardYellowSoft,
    onSecondaryContainer = Ink,
    tertiary = Color(0xFF3C6FD8),
    onTertiary = Color.White,
    background = Color.White,
    onBackground = Ink,
    surface = Color.White,
    onSurface = Ink,
    surfaceVariant = Color(0xFFF5F5F5),
    onSurfaceVariant = InkSoft,
    surfaceContainerLowest = Color.White,
    surfaceContainerLow = Color(0xFFFAFAFA),
    surfaceContainer = Color(0xFFF7F7F7),
    surfaceContainerHigh = Color(0xFFF2F2F2),
    surfaceContainerHighest = Color(0xFFEDEDED),
    // 입력 칸 테두리와 흐린 상태 글자에도 쓰이므로 흰 바탕에서 4.5:1 이상
    outline = Color(0xFF767676),
    outlineVariant = Line,
    error = Color(0xFFD93025),
    onError = Color.White,
)

private val DarkColors = darkColorScheme(
    primary = NamecardYellow,
    onPrimary = Ink,
    primaryContainer = NamecardYellow,
    onPrimaryContainer = Ink,
    secondary = Color(0xFFEDEDED),
    onSecondary = Ink,
    secondaryContainer = Color(0xFF4A4330),
    onSecondaryContainer = Color(0xFFFFF3C4),
    tertiary = Color(0xFF8AB4F8),
    onTertiary = Ink,
    background = Color(0xFF1E1E1E),
    onBackground = Color(0xFFEDEDED),
    surface = Color(0xFF1E1E1E),
    onSurface = Color(0xFFEDEDED),
    surfaceVariant = Color(0xFF2C2C2C),
    onSurfaceVariant = Color(0xFFB3B3B3),
    surfaceContainerLowest = Color(0xFF181818),
    surfaceContainerLow = Color(0xFF232323),
    surfaceContainer = Color(0xFF262626),
    surfaceContainerHigh = Color(0xFF2C2C2C),
    surfaceContainerHighest = Color(0xFF333333),
    outline = Color(0xFF8F8F8F), // 짙은 회색 바탕에서 4.5:1 이상
    outlineVariant = Color(0xFF3A3A3A),
    error = Color(0xFFF28B82),
    onError = Ink,
)

private val NamecardShapes = Shapes(
    extraSmall = RoundedCornerShape(8.dp),
    small = RoundedCornerShape(12.dp),
    medium = RoundedCornerShape(16.dp),
    large = RoundedCornerShape(20.dp),
    extraLarge = RoundedCornerShape(28.dp),
)

// 제목은 굵게, 본문은 줄 간격을 넉넉하게
private val NamecardTypography = Typography().let { base ->
    base.copy(
        headlineSmall = base.headlineSmall.copy(fontWeight = FontWeight.Bold),
        titleLarge = base.titleLarge.copy(fontWeight = FontWeight.Bold),
        titleMedium = base.titleMedium.copy(fontWeight = FontWeight.SemiBold),
        titleSmall = base.titleSmall.copy(fontWeight = FontWeight.SemiBold),
        bodyLarge = base.bodyLarge.copy(lineHeight = 26.sp),
        bodyMedium = base.bodyMedium.copy(lineHeight = 22.sp),
        bodySmall = base.bodySmall.copy(lineHeight = 18.sp),
        labelLarge = base.labelLarge.copy(fontWeight = FontWeight.SemiBold),
    )
}

/** 앱 전체 테마. darkTheme을 주지 않으면 기기의 어두운 모드를 따른다. 상태 표시줄 아이콘 색은 MainActivity가 같은 값으로 맞춘다. */
@Composable
fun NamecardTheme(darkTheme: Boolean = isSystemInDarkTheme(), content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = if (darkTheme) DarkColors else LightColors,
        shapes = NamecardShapes,
        typography = NamecardTypography,
        content = content,
    )
}
