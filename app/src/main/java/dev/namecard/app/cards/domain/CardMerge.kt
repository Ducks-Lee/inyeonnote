package dev.namecard.app.cards.domain

import java.time.Instant

// 도메인 계층: 같은 사람 명함 합치기의 자료 형태와 규칙. 서버(cards/domain.py의 plan_merge)와 같은 규칙으로
// 합친 결과를 미리 보여 준다. 실제 합치기와 최종 검사는 서버가 한다.

/** 명함 하나의 전화번호 상한. 서버와 같은 값이다. */
const val MAX_PHONES = 10

/** 합치기 요청에서 두 명함을 가리키는 이름. 키는 서버가 쓰는 값과 같다. */
enum class MergeSide(val key: String) { FIRST("first"), SECOND("second") }

/** 같은 사람으로 보이는 명함 후보. strong: 휴대폰 번호나 개인 이메일이 같음, medium: 이름과 회사가 같음. */
data class MergeCandidate(val card: Card, val strong: Boolean, val reasons: List<String>)

/**
 * 합치기 요청. firstVersion, secondVersion: 마지막으로 받은 두 명함의 판 번호.
 * choices: 칸마다 어느 명함의 값을 쓸지. phones: 남길 전화번호(합쳐서 10개를 넘을 때만 보낸다).
 */
data class MergeRequest(
    val firstId: String,
    val firstVersion: Int,
    val secondId: String,
    val secondVersion: Int,
    val choices: Map<CardField, MergeSide>,
    val phones: List<String>?,
) {
    /**
     * 문자열 목록으로 바꾼다. 앱이 정리됐다 다시 떠도 같은 요청을 다시 보낼 수 있게 화면 상태 보관소에 넣는 데 쓴다.
     * 같은 요청이면 같은 목록이 나오므로 요청 고유 번호를 정하는 데도 쓴다.
     */
    fun toParts(): List<String> =
        listOf(firstId, firstVersion.toString(), secondId, secondVersion.toString(), choices.size.toString()) +
            choices.entries.sortedBy { it.key.ordinal }.flatMap { listOf(it.key.key, it.value.key) } +
            listOf(phones?.size?.toString() ?: "-1") + phones.orEmpty()

    companion object {
        /** toParts의 반대. 모양이 맞지 않으면 null. */
        fun fromParts(parts: List<String>): MergeRequest? = runCatching {
            val choiceCount = parts[4].toInt()
            val choices = (0 until choiceCount).associate { i ->
                val field = CardField.entries.first { it.key == parts[5 + i * 2] }
                val side = MergeSide.entries.first { it.key == parts[6 + i * 2] }
                field to side
            }
            val phoneAt = 5 + choiceCount * 2
            val phoneCount = parts[phoneAt].toInt()
            val phones = if (phoneCount < 0) null else parts.subList(phoneAt + 1, phoneAt + 1 + phoneCount).toList()
            require(parts.size == phoneAt + 1 + maxOf(phoneCount, 0))
            MergeRequest(parts[0], parts[1].toInt(), parts[2], parts[3].toInt(), choices, phones)
        }.getOrNull()
    }
}

/** 합친 결과. undoUntil까지 되돌릴 수 있다. */
data class MergeResult(val card: Card, val mergeId: String, val undoUntil: Instant)

/** 되돌린 결과. targetFieldsRestored가 false면 합친 뒤 남긴 명함을 고친 적이 있어 칸 값은 그대로 두었다. */
data class UndoResult(val target: Card, val restored: Card, val targetFieldsRestored: Boolean)

/** 아직 되돌릴 수 있는 합친 기록. sourceName: 합치면서 지운 명함의 이름. */
data class MergeRecord(val mergeId: String, val sourceName: String, val createdAt: Instant, val undoUntil: Instant)

/**
 * 두 명함을 비교 화면에 올린 상태. first는 지금 보던 명함, second는 고른 후보.
 * 서버는 먼저 저장한 명함을 남기고 나중에 저장한 명함을 지운다. 칸 값의 기본은 나중에 저장한 명함의 값이고,
 * 그 값이 비어 있으면 먼저 저장한 명함의 값이다.
 */
data class MergeDraft(
    val first: Card,
    val second: Card,
    val choices: Map<CardField, MergeSide>,
    val pickedPhones: List<String>, // 전화번호가 10개를 넘을 때 남길 번호. 넘지 않으면 비워 둔다
) {
    /** 나중에 저장한 쪽(지워질 명함). 저장 시각이 같으면 번호가 큰 쪽(서버와 같은 기준). */
    val newerSide: MergeSide get() = if (isNewer(second, first)) MergeSide.SECOND else MergeSide.FIRST

    fun card(side: MergeSide): Card = if (side == MergeSide.FIRST) first else second

    /** 두 명함의 값이 달라 사용자가 고를 칸. 한쪽만 값이 있어도 고를 수 있다(빈 값을 고르면 칸이 빈다). */
    val differingFields: List<CardField>
        get() = CardField.entries.filter { first.fields[it].trim() != second.fields[it].trim() }

    /** 두 명함의 전화번호를 합치고 같은 번호를 뺀 목록. 나중에 저장한 명함의 번호가 앞이다. */
    val unionPhones: List<String>
        get() {
            val newer = card(newerSide).fields.phones
            val older = card(other(newerSide)).fields.phones
            return unionPhones(newer, older)
        }

    /** 합친 전화번호가 10개를 넘어 남길 번호를 골라야 하는지. */
    val needsPhonePick: Boolean get() = unionPhones.size > MAX_PHONES

    /** 지금 선택으로 합쳤을 때의 칸 값(미리 보기). */
    fun preview(): CardFields {
        var fields = CardFields(phones = if (needsPhonePick) pickedPhones else unionPhones)
        CardField.entries.forEach { field -> fields = fields.with(field, card(sideFor(field)).fields[field].trim()) }
        return fields
    }

    /** 고르지 않아 "예전 정보" 메모로 남을 값(칸 이름, 값). 빠진 전화번호도 포함한다. */
    fun leftOver(): List<Pair<String, String>> {
        val out = mutableListOf<Pair<String, String>>()
        CardField.entries.forEach { field ->
            val kept = card(sideFor(field)).fields[field].trim()
            val left = card(other(sideFor(field))).fields[field].trim()
            if (left.isNotEmpty() && left != kept) out += field.key to left
        }
        if (needsPhonePick) {
            val picked = pickedPhones.map(::phoneKey).toSet()
            unionPhones.filter { phoneKey(it) !in picked }.forEach { out += PHONES_KEY to it }
        }
        return out
    }

    /** 이 칸에 쓸 쪽. 고른 적이 없으면 서버 기본 규칙(나중 명함 값, 비었으면 먼저 명함 값)을 따른다. */
    fun sideFor(field: CardField): MergeSide = choices[field] ?: defaultSide(field)

    fun choose(field: CardField, side: MergeSide): MergeDraft = copy(choices = choices + (field to side))

    /** 전화번호 하나를 남길지 바꾼다. 이미 10개를 골랐으면 더 고를 수 없다. */
    fun togglePhone(phone: String): MergeDraft {
        val key = phoneKey(phone)
        return if (pickedPhones.any { phoneKey(it) == key }) {
            copy(pickedPhones = pickedPhones.filter { phoneKey(it) != key })
        } else if (pickedPhones.size < MAX_PHONES) {
            copy(pickedPhones = unionPhones.filter { p -> phoneKey(p) == key || pickedPhones.any { phoneKey(it) == phoneKey(p) } })
        } else {
            this
        }
    }

    /** 합치기를 보낼 수 있는지. 전화번호를 골라야 하면 1개 이상 10개 이하로 골라야 한다. */
    val canSubmit: Boolean get() = !needsPhonePick || pickedPhones.size in 1..MAX_PHONES

    /**
     * 서버에 보낼 요청. 값이 다른 칸은 모두 명시적으로 보낸다(서버 기본 규칙과 결과가 같지만,
     * 화면에 보인 선택을 그대로 보내 둘이 어긋나지 않게 하기 위해서다).
     */
    fun toRequest(): MergeRequest = MergeRequest(
        firstId = first.id,
        firstVersion = first.version,
        secondId = second.id,
        secondVersion = second.version,
        choices = differingFields.associateWith { sideFor(it) },
        phones = if (needsPhonePick) pickedPhones else null,
    )

    /** 최신 명함으로 바꾼다(다른 곳에서 먼저 고쳐 다시 비교할 때). 고른 칸은 그대로 두고, 없어진 전화번호는 뺀다. */
    fun refreshed(latestFirst: Card, latestSecond: Card): MergeDraft {
        val next = copy(first = latestFirst, second = latestSecond)
        val keys = next.unionPhones.map(::phoneKey).toSet()
        val kept = pickedPhones.filter { phoneKey(it) in keys }
        return next.copy(pickedPhones = if (next.needsPhonePick) kept.ifEmpty { next.unionPhones.take(MAX_PHONES) } else emptyList())
    }

    /** 앞서 보낸 요청의 칸 선택과 고른 전화번호를 다시 채운다. 지금 두 명함에 없는 번호는 뺀다. */
    fun restoredFrom(request: MergeRequest): MergeDraft {
        val next = copy(choices = request.choices)
        val phones = request.phones ?: return next
        if (!next.needsPhonePick) return next
        val keys = phones.map(::phoneKey).toSet()
        val picked = next.unionPhones.filter { phoneKey(it) in keys }.take(MAX_PHONES)
        return next.copy(pickedPhones = picked.ifEmpty { next.unionPhones.take(MAX_PHONES) })
    }

    private fun defaultSide(field: CardField): MergeSide {
        val newer = newerSide
        return if (card(newer).fields[field].isNotBlank()) newer else other(newer)
    }

    companion object {
        /** 처음 비교 화면. 전화번호를 골라야 하면 나중 명함 번호부터 10개를 미리 골라 둔다. */
        fun start(first: Card, second: Card): MergeDraft {
            val draft = MergeDraft(first, second, emptyMap(), emptyList())
            return if (draft.needsPhonePick) draft.copy(pickedPhones = draft.unionPhones.take(MAX_PHONES)) else draft
        }
    }
}

private fun other(side: MergeSide) = if (side == MergeSide.FIRST) MergeSide.SECOND else MergeSide.FIRST

/** a가 b보다 나중에 저장한 명함인지. 저장 시각을 모르면 번호로만 비교한다. */
private fun isNewer(a: Card, b: Card): Boolean {
    val ta = a.createdAt
    val tb = b.createdAt
    if (ta != null && tb != null && ta != tb) return ta > tb
    return a.id > b.id
}

/** 비교용 전화번호: 숫자만 남기고, +82로 시작하면 앞의 82를 0으로 바꾼다(+82 10 → 010). 서버와 같은 규칙이다. */
fun phoneKey(phone: String): String {
    val digits = phone.filter { it.isDigit() }
    if (phone.trim().startsWith("+82") && digits.startsWith("82")) return "0" + digits.drop(2).trimStart('0')
    return digits
}

/** 두 번호 목록을 합쳐 같은 번호(비교용 모양 기준)를 뺀다. 앞 목록의 번호가 앞에 온다. */
fun unionPhones(newer: List<String>, older: List<String>): List<String> {
    val seen = mutableSetOf<String>()
    return (newer + older).filter { it.isNotBlank() && seen.add(phoneKey(it)) }
}

/**
 * 이어서 합치기 경고. 합치면 나중에 저장한 명함이 지워지는데, 서버는 지우는 명함에 남아 있던 합친 기록도 함께 지운다.
 * 그래서 지워질 명함(newerRecords: 그 명함으로 합친 기록 중 아직 되돌릴 수 있는 것)에 기록이 있으면
 * 그 앞의 합치기는 더 이상 되돌릴 수 없게 된다. 남길 명함의 기록은 그대로 남는다.
 */
fun chainedMergeWarning(newerRecords: List<MergeRecord>): String? =
    undoLossWarning(newerRecords, "지워질 명함에", "이번에 합치면")

/** 명함을 지울 때의 같은 경고. 명함을 지우면 그 명함으로 합친 기록도 함께 지워진다. */
fun deleteUndoLossWarning(records: List<MergeRecord>): String? =
    undoLossWarning(records, "이 명함에", "지우면")

private fun undoLossWarning(records: List<MergeRecord>, where: String, action: String): String? {
    if (records.isEmpty()) return null
    val names = records.map { it.sourceName.ifBlank { "이름 없는 명함" } }.distinct().joinToString(", ")
    return "$where 아직 되돌릴 수 있는 합치기가 있습니다($names). $action 그 합치기는 되돌릴 수 없게 됩니다."
}
