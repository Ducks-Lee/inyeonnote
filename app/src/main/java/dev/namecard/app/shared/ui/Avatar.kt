package dev.namecard.app.shared.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

// 표현 계층(공통): 사진이 없는 사람을 이름 첫 글자 동그라미로 보여 준다(메신저 친구 목록처럼).

/** 동그라미에 넣을 글자. 이름(없으면 회사)의 첫 글자. 둘 다 비었으면 "?". 영문은 대문자로. */
fun avatarInitial(name: String, fallback: String = ""): String {
    val source = name.trim().ifEmpty { fallback.trim() }
    val first = source.firstOrNull() ?: return "?"
    // 이모지처럼 두 칸짜리 글자가 반으로 잘리지 않게 한 글자(코드 포인트) 단위로 자른다
    val end = source.offsetByCodePoints(0, 1)
    return if (first.isLetter()) source.substring(0, end).uppercase() else source.substring(0, end)
}

@Composable
fun InitialAvatar(name: String, fallback: String = "", size: Dp = 44.dp, modifier: Modifier = Modifier) {
    Box(
        // 바로 옆에 이름이 보이므로 화면 읽기 프로그램은 첫 글자를 따로 읽지 않는다
        modifier.size(size).clip(CircleShape).background(MaterialTheme.colorScheme.secondaryContainer).clearAndSetSemantics {},
        contentAlignment = Alignment.Center,
    ) {
        Text(
            avatarInitial(name, fallback),
            color = MaterialTheme.colorScheme.onSecondaryContainer,
            fontWeight = FontWeight.Bold,
            fontSize = (size.value * 0.4f).sp,
        )
    }
}
