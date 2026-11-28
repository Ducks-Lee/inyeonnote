package dev.namecard.app.meetings.domain

import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

// 도메인 계층: 회의 기록을 다른 앱(메신저, 노트 등)으로 보낼 글 만들기.

private val SHARE_DATE = DateTimeFormatter.ofPattern("yyyy년 M월 d일 (E)", Locale.KOREAN)
private val SHARE_TIME = DateTimeFormatter.ofPattern("HH:mm", Locale.KOREAN)

/**
 * 회의 기록을 보낼 글. 제목, 일시, 참석자 이름은 늘 넣고, 요약과 회의 내용은 사용자가 고른 것만 넣는다.
 * 회의 내용은 직접 쓴 기록이라 기본으로는 넣지 않는다(화면이 기본값을 정한다).
 * 일시는 회의를 기록한 시간대 기준이다. 끝나는 날이 다르면 끝 날짜도 적는다.
 */
fun meetingShareText(
    meeting: Meeting,
    attendeeNames: List<String>,
    includeSummary: Boolean,
    includeBody: Boolean,
): String {
    val zone = runCatching { ZoneId.of(meeting.timeZone) }.getOrDefault(ZoneId.systemDefault())
    val start = meeting.startsAt.atZone(zone)
    val end = meeting.endsAt.atZone(zone)
    val whenText = if (start.toLocalDate() == end.toLocalDate()) {
        "${SHARE_DATE.format(start)} ${SHARE_TIME.format(start)}–${SHARE_TIME.format(end)}"
    } else {
        "${SHARE_DATE.format(start)} ${SHARE_TIME.format(start)} – ${SHARE_DATE.format(end)} ${SHARE_TIME.format(end)}"
    }
    val lines = mutableListOf(meeting.title.trim(), "일시: $whenText")
    val names = attendeeNames.map { it.trim() }.filter { it.isNotEmpty() }
    if (names.isNotEmpty()) lines += "참석자: " + names.joinToString(", ")
    if (includeSummary && meeting.summary.isNotBlank()) lines += listOf("", "요약", meeting.summary.trim())
    if (includeBody && meeting.body.isNotBlank()) lines += listOf("", "회의 내용", meeting.body.trim())
    return lines.joinToString("\n")
}
