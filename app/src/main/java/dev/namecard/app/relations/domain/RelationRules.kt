package dev.namecard.app.relations.domain

import java.time.LocalDate
import java.time.LocalTime
import java.time.temporal.ChronoUnit

// 도메인 계층: 알림 계산 규칙(인맥 관리 설계안 결정 3-2, 3-3, 5-2). 화면과 하루 한 번 검사가 함께 쓴다.

/** 한 사람의 알림 상태. 목록에서는 모두 보이고, 알림은 NOTIFY만 간다. */
enum class ReminderState(val label: String) {
    NOTIFY("알림"),
    GLOBAL_OFF("전체 알림 꺼짐"),
    SNOOZED("잠시 쉼"),
    MUTED("알림 끔"),
}

/** 기간을 넘긴 사람 한 명. */
data class OverduePerson(
    val card: DigestCard,
    val intervalDays: Int,
    val baseDate: LocalDate,
    val dueOn: LocalDate,
    val daysOver: Long,
    val state: ReminderState,
)

/** 분류의 실제 설정. 세부 분류에 설정이 없으면 큰 분류를 따른다. 큰 분류에도 없으면 켬·기간 없음(기본값). */
data class EffectiveGroup(val on: Boolean, val intervalDays: Int?)

fun effectiveGroup(group: RelationGroup, byId: Map<String, RelationGroup>): EffectiveGroup {
    val parent = group.parentId?.let { byId[it] }
    val notify = group.notify.takeIf { it != NotifySetting.FOLLOW } ?: parent?.notify ?: NotifySetting.FOLLOW
    return EffectiveGroup(on = notify != NotifySetting.OFF, intervalDays = group.intervalDays ?: parent?.intervalDays)
}

/** 붙은 분류 중 지금 있는 것(그사이 지워진 분류 번호는 뺀다). */
private fun groupsOf(card: DigestCard, byId: Map<String, RelationGroup>): List<RelationGroup> =
    card.groupIds.mapNotNull { byId[it] }

/**
 * 알림을 보낼지(기간과 따로). 적용 순서:
 * 전체 알림 꺼짐 > [1주 뒤 다시] > 사람별 끔 > 사람별 켬 > 따름이면 붙은 분류 중 하나라도 켜짐 > 분류가 모두 꺼짐.
 * 분류가 없는 사람은 기본값(켬)을 따른다.
 */
fun reminderState(card: DigestCard, prefs: RelationPreferences, byId: Map<String, RelationGroup>, today: LocalDate): ReminderState {
    if (!prefs.enabled) return ReminderState.GLOBAL_OFF
    val snooze = card.setting.snoozeUntil
    if (snooze != null && !today.isAfter(snooze)) return ReminderState.SNOOZED
    return when (card.setting.notify) {
        NotifySetting.OFF -> ReminderState.MUTED
        NotifySetting.ON -> ReminderState.NOTIFY
        NotifySetting.FOLLOW -> {
            val groups = groupsOf(card, byId)
            if (groups.isEmpty() || groups.any { effectiveGroup(it, byId).on }) ReminderState.NOTIFY else ReminderState.MUTED
        }
    }
}

/** 기간: 사람별 기간 > 켜진 분류의 기간 중 가장 짧은 것 > 기본 기간. */
fun intervalDays(card: DigestCard, prefs: RelationPreferences, byId: Map<String, RelationGroup>): Int {
    card.setting.intervalDays?.let { return it }
    val groupIntervals = groupsOf(card, byId).map { effectiveGroup(it, byId) }.filter { it.on }.mapNotNull { it.intervalDays }
    return groupIntervals.minOrNull() ?: prefs.defaultIntervalDays
}

/** 기준일: 마지막 연락일, 알림을 켠 날, 명함 등록일 중 가장 늦은 날. 켜자마자 알림이 쏟아지지 않게 한다. */
fun baseDate(card: DigestCard, prefs: RelationPreferences): LocalDate =
    listOfNotNull(card.lastContactOn, prefs.enabledOn, card.createdOn).max()

/**
 * 기간을 넘긴 사람 모두(오래 넘긴 사람부터). 알림을 끈 사람과 쉬는 사람도 넣고 상태로 구별한다.
 * 전체 알림을 꺼도 목록은 보인다(그때는 켠 날을 기준일에서 뺀다).
 */
fun overduePeople(digest: Digest, today: LocalDate = digest.today): List<OverduePerson> {
    val byId = digest.groups.associateBy { it.id }
    val prefs = digest.preferences
    return digest.cards.mapNotNull { card ->
        val interval = intervalDays(card, prefs, byId)
        val base = baseDate(card, if (prefs.enabled) prefs else prefs.copy(enabledOn = null))
        val due = base.plusDays(interval.toLong())
        if (today.isBefore(due)) {
            null
        } else {
            OverduePerson(card, interval, base, due, ChronoUnit.DAYS.between(due, today), reminderState(card, prefs, byId, today))
        }
    }.sortedWith(compareByDescending<OverduePerson> { it.daysOver }.thenBy { it.card.name })
}

/** 오늘 알릴 사람. */
fun reminderTargets(digest: Digest, today: LocalDate = digest.today): List<OverduePerson> =
    overduePeople(digest, today).filter { it.state == ReminderState.NOTIFY }

/** 묶음 알림 글. 예: "김민수 님 외 2명에게 연락한 지 오래되었습니다". */
fun reminderText(targets: List<OverduePerson>): String {
    val first = targets.firstOrNull() ?: return ""
    val name = first.card.name.ifBlank { "이름 없는 명함" }
    return if (targets.size == 1) "$name 님에게 연락한 지 ${first.intervalDays + first.daysOver}일이 지났습니다"
    else "$name 님 외 ${targets.size - 1}명에게 연락한 지 오래되었습니다"
}

// --- 분류 ---

/** 화면에 보일 분류 이름. 세부 분류는 "거래처 > 구매". */
fun groupLabel(group: RelationGroup, byId: Map<String, RelationGroup>): String {
    val parent = group.parentId?.let { byId[it] } ?: return group.name
    return "${parent.name} > ${group.name}"
}

/** 큰 분류 아래 세부 분류를 붙인 순서. 큰 분류, 그 세부 분류들, 다음 큰 분류 … */
fun orderedGroups(groups: List<RelationGroup>): List<RelationGroup> {
    val tops = groups.filter { it.parentId == null }.sortedWith(compareBy({ it.sortOrder }, { it.name }))
    val topIds = tops.map { it.id }.toSet()
    return tops.flatMap { top ->
        listOf(top) + groups.filter { it.parentId == top.id }.sortedWith(compareBy({ it.sortOrder }, { it.name }))
    } + groups.filter { it.parentId != null && it.parentId !in topIds }
}

/** 이 분류(큰 분류면 세부 분류까지)를 지우면 분류가 빠지는 명함 수. "명함 N장에서 이 분류가 빠집니다"에 쓴다. */
fun cardsLosingGroup(groupId: String, groups: List<RelationGroup>, cards: List<DigestCard>): Int {
    val gone = setOf(groupId) + groups.filter { it.parentId == groupId }.map { it.id }
    return cards.count { card -> card.groupIds.any { it in gone } }
}

/** 이 분류로 걸러 볼 명함. 큰 분류를 고르면 세부 분류에 든 명함도 함께 보인다. */
fun cardIdsInGroup(groupId: String, groups: List<RelationGroup>, cards: List<DigestCard>): Set<String> {
    val wanted = setOf(groupId) + groups.filter { it.parentId == groupId }.map { it.id }
    return cards.filter { card -> card.groupIds.any { it in wanted } }.map { it.cardId }.toSet()
}

/** 분류 이름 확인. 문제가 없으면 null. */
fun checkGroupName(name: String): String? {
    val cleaned = name.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")
    return when {
        cleaned.isEmpty() -> "분류 이름을 입력해 주세요"
        cleaned.length > MAX_GROUP_NAME -> "분류 이름은 ${MAX_GROUP_NAME}자까지 쓸 수 있습니다"
        else -> null
    }
}

/** 기간 입력 확인. 빈 칸은 "따름"(null). 숫자가 아니거나 범위를 벗어나면 문제 문장. */
fun parseInterval(text: String): Result<Int?> {
    val t = text.trim()
    if (t.isEmpty()) return Result.success(null)
    val n = t.toIntOrNull() ?: return Result.failure(IllegalArgumentException("기간은 숫자(일)로 입력해 주세요"))
    if (n !in MIN_INTERVAL_DAYS..MAX_INTERVAL_DAYS) {
        return Result.failure(IllegalArgumentException("기간은 ${MIN_INTERVAL_DAYS}일부터 ${MAX_INTERVAL_DAYS}일까지 정할 수 있습니다"))
    }
    return Result.success(n)
}

// --- 명함 화면 숫자 ---

/** 수단별 횟수를 한 줄로. 예: "전화 2, 회의 1". 없으면 "없음". */
fun countsText(counts: Map<String, Int>): String {
    val order = ContactChannel.entries.map { it.wire } + "meeting"
    val text = order.mapNotNull { key ->
        val n = counts[key] ?: return@mapNotNull null
        if (n == 0) null else "${if (key == "meeting") "회의" else ContactChannel.of(key).label} $n"
    }.joinToString(", ")
    return text.ifEmpty { "없음" }
}

// --- 알림 시각 ---

val DEFAULT_REMINDER_TIME: LocalTime = LocalTime.of(9, 0)
