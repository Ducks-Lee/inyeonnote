package dev.namecard.app.cards.domain

import java.time.Instant

// 도메인 계층: 명함 자료 형태와 규칙. 안드로이드나 서버 통신 코드를 가져다 쓰지 않는다.

/** 글자로 된 명함 항목. 전화번호는 여러 개라 따로 둔다. 키는 서버가 쓰는 이름과 같다. */
enum class CardField(val key: String) {
    NAME("name"),
    COMPANY("company"),
    DEPARTMENT("department"),
    TITLE("title"),
    EMAIL("email"),
    ADDRESS("address"),
    WEBSITE("website"),
}

/** 사용자가 입력하거나 고치는 명함 내용. */
data class CardFields(
    val name: String = "",
    val company: String = "",
    val department: String = "",
    val title: String = "",
    val phones: List<String> = emptyList(),
    val email: String = "",
    val address: String = "",
    val website: String = "",
) {
    operator fun get(field: CardField): String = when (field) {
        CardField.NAME -> name
        CardField.COMPANY -> company
        CardField.DEPARTMENT -> department
        CardField.TITLE -> title
        CardField.EMAIL -> email
        CardField.ADDRESS -> address
        CardField.WEBSITE -> website
    }

    fun with(field: CardField, value: String): CardFields = when (field) {
        CardField.NAME -> copy(name = value)
        CardField.COMPANY -> copy(company = value)
        CardField.DEPARTMENT -> copy(department = value)
        CardField.TITLE -> copy(title = value)
        CardField.EMAIL -> copy(email = value)
        CardField.ADDRESS -> copy(address = value)
        CardField.WEBSITE -> copy(website = value)
    }

    /** 앞뒤 공백을 지우고 빈 전화번호를 뺀다. 서버도 같은 정리를 한 뒤 검증한다. */
    fun normalized(): CardFields = CardFields(
        name = name.trim(),
        company = company.trim(),
        department = department.trim(),
        title = title.trim(),
        phones = phones.map { it.trim() }.filter { it.isNotEmpty() },
        email = email.trim(),
        address = address.trim(),
        website = website.trim(),
    )

    /** 목록에 보일 이름. 이름이 없으면 회사 이름. */
    val displayName: String get() = name.ifBlank { company }

    /**
     * 같은 이름의 명함을 구별할 수 있게 회사 이름을 붙인 이름. 예: "박준호 · (주)케이테크솔루션".
     * 회사가 비었거나 이름 대신 회사 이름을 보이는 경우에는 displayName과 같다.
     */
    val nameWithCompany: String get() {
        val n = name.trim()
        val c = company.trim()
        return if (n.isEmpty() || c.isEmpty()) displayName.trim() else "$n · $c"
    }

    /** 공백과 빈 전화번호 칸을 빼고 보면 내용이 같은지. 편집 화면에서 바뀐 것이 있는지 볼 때 쓴다. */
    fun sameContentAs(other: CardFields): Boolean = normalized() == other.normalized()

    /**
     * 목록 검색어에 맞는지. 이름, 회사, 부서, 직함, 이메일, 전화번호에서 찾는다.
     * 대소문자와 앞뒤 공백은 무시한다. 전화번호는 하이픈, 공백, 괄호, 점을 빼고 숫자끼리 비교하고,
     * 한국 국가번호(+82 10-…)는 국내 형식(010-…)으로 바꿔 비교한다. 빈 검색어는 모두 맞는다.
     */
    fun matches(query: String): Boolean {
        val q = query.trim().lowercase()
        if (q.isEmpty()) return true
        if (listOf(name, company, department, title, email).any { it.lowercase().contains(q) }) return true
        val digits = phoneDigits(q)
        if (digits.isEmpty() || !digits.all { it.isDigit() }) return false
        return phones.any { phoneDigits(it).contains(digits) }
    }

    private companion object {
        const val PHONE_SEPARATORS = "-().+"

        /** 구분 문자와 모든 종류의 공백(웹에서 복사한 줄바꿈 없는 공백 포함)을 빼고, +82로 시작하면 국내 형식으로 바꾼다. */
        fun phoneDigits(text: String): String {
            val compact = text.trim()
            val korean = if (compact.startsWith("+82")) {
                "0" + compact.removePrefix("+82").trimStart().removePrefix("(0)").removePrefix("0")
            } else {
                compact
            }
            return korean.filterNot { it.isWhitespace() || it in PHONE_SEPARATORS }
        }
    }
}

/** 메모가 어디서 왔는지. 키는 서버가 쓰는 값과 같다. */
enum class NoteSource(val key: String) {
    HANDWRITING("handwriting"), // 명함에 펜으로 적은 글씨(촬영 인식으로 읽음)
    TYPED("typed"), // 사용자가 직접 입력
    MERGED("merged"), // 명함을 합칠 때 고르지 않은 예전 값을 남긴 "예전 정보" 메모(서버가 만든다)
    ;

    companion object {
        fun of(key: String): NoteSource = entries.firstOrNull { it.key == key } ?: TYPED
    }
}

/**
 * 명함에 붙은 메모 하나. 메모는 여러 개를 붙일 수 있고 각자 판 번호를 가진다.
 * 메모를 추가하거나 고쳐도 명함의 판 번호는 오르지 않는다. 메모는 개인 기록이라 교환으로 내보내지 않는다.
 */
data class Note(
    val id: String,
    val text: String,
    val source: NoteSource,
    val createdAt: Instant,
    val updatedAt: Instant,
    val version: Int,
)

/** 메모 하나의 글자 수 상한. 서버와 같은 값이다. */
const val NOTE_MAX_LENGTH = 2000

/**
 * 서버와 같은 기준으로 센 메모 글자 수: 앞뒤 공백을 뺀 뒤, 이모지처럼 두 칸을 쓰는 글자도 한 글자로 센다.
 * 화면이 저장 전에 상한을 넘었는지 알려 주는 데 쓴다.
 */
fun noteLength(text: String): Int {
    // Kotlin의 trim()은 U+0085(다음 줄 문자)를 남기지만 서버(Python strip)는 지운다. 그 차이를 맞춘다
    val trimmed = text.trim { it.isWhitespace() || it == '' }
    return trimmed.codePointCount(0, trimmed.length)
}

/** 새로 붙일 메모 내용. */
data class NoteDraft(val text: String, val source: NoteSource = NoteSource.TYPED)

data class Card(
    val id: String,
    val fields: CardFields,
    val version: Int, // 서버가 명함 항목을 고칠 때마다 1씩 올린다
    val notes: List<Note> = emptyList(), // 만든 순서
    val createdAt: Instant? = null, // 서버에 처음 저장한 시각. 합칠 때 어느 명함을 남길지 미리 보여 주는 데 쓴다
    // 명함 사진 번호. 사진이 없으면 null. 사진을 바꿀 때마다 바뀌어 사진 캐시의 열쇠로 쓴다
    val photoId: String? = null,
)

/** 수정할 때 바뀐 항목만 보낸다. 다른 곳에서 고친 항목을 덮어쓰지 않기 위해서다. */
data class CardChanges(
    val text: Map<CardField, String>,
    val phones: List<String>?, // null이면 전화번호는 그대로
) {
    val isEmpty: Boolean get() = text.isEmpty() && phones == null

    companion object {
        fun between(before: CardFields, after: CardFields): CardChanges = CardChanges(
            text = CardField.entries.filter { before[it] != after[it] }.associateWith { after[it] },
            phones = after.phones.takeIf { it != before.phones },
        )
    }
}

/** 전화번호 목록 전체를 한 칸처럼 다룰 때 쓰는 키. */
const val PHONES_KEY = "phones"

/**
 * 다른 곳에서 먼저 고쳐 저장하지 못한 뒤 최신 내용을 다시 불러온 결과.
 * fields: 화면에 채울 내용. conflicts: 내가 고친 칸인데 다른 곳에서도 다르게 고친 칸(키 → 다른 곳에서 고친 값).
 */
data class ReloadMerge(val fields: CardFields, val conflicts: Map<String, String>)

/**
 * 충돌 뒤 다시 불러올 때 입력하던 내용을 잃지 않게 칸마다 합친다.
 * - 내가 고치지 않은 칸(불러온 값과 같음): 다른 곳에서 고친 최신 값으로 바꾼다.
 * - 내가 고친 칸: 내 값을 그대로 둔다. 다른 곳에서도 다른 값으로 고쳤으면 충돌로 표시해 사용자가 보고 정하게 한다.
 * 전화번호는 목록 전체를 한 칸으로 본다. 서버도 전화번호를 목록 통째로 바꾸기 때문이다.
 * 비교는 저장할 때와 같은 정리(앞뒤 공백 제거, 빈 전화번호 제외)를 한 값으로 한다.
 * previousConflicts: 앞서 다시 불러왔을 때 표시했는데 사용자가 아직 손대지 않은 칸. 또 충돌이 나서 다시 불러와도
 * 내 값이 최신 값과 다르면 표시를 남긴다. 기준이 앞선 최신 값으로 바뀌어 표시가 조용히 사라지는 것을 막기 위해서다.
 */
fun mergeAfterConflict(
    base: CardFields,
    mine: CardFields,
    latest: CardFields,
    previousConflicts: Set<String> = emptySet(),
): ReloadMerge {
    val cleanMine = mine.normalized()
    var fields = latest
    val conflicts = linkedMapOf<String, String>()
    CardField.entries.forEach { field ->
        if (cleanMine[field] != base[field]) {
            fields = fields.with(field, mine[field])
            if (latest[field] != base[field] && latest[field] != cleanMine[field]) conflicts[field.key] = latest[field]
        }
    }
    if (cleanMine.phones != base.phones) {
        fields = fields.copy(phones = mine.phones)
        if (latest.phones != base.phones && latest.phones != cleanMine.phones) {
            conflicts[PHONES_KEY] = latest.phones.joinToString(", ")
        }
    }
    previousConflicts.forEach { key ->
        if (key in conflicts) return@forEach
        if (key == PHONES_KEY) {
            if (cleanMine.phones != latest.phones) conflicts[key] = latest.phones.joinToString(", ")
        } else {
            val field = CardField.entries.firstOrNull { it.key == key } ?: return@forEach
            if (cleanMine[field] != latest[field]) conflicts[key] = latest[field]
        }
    }
    return ReloadMerge(fields, conflicts)
}

/** 서버 검증에서 걸린 칸. phoneIndex는 전화번호 칸일 때 몇 번째인지(정리한 목록 기준). */
data class FieldProblem(val field: String, val phoneIndex: Int?, val message: String)

/** 명함 저장소에서 날 수 있는 실패. 화면은 이 종류에 따라 다르게 안내한다. */
sealed class CardError(message: String, cause: Throwable? = null) : Exception(message, cause) {
    class Invalid(val problems: List<FieldProblem>, message: String) : CardError(message)
    /** 명함이나 메모를 다른 곳에서 먼저 고쳤다(판 번호가 다름). */
    class ChangedElsewhere(message: String) : CardError(message)
    class NotFound(message: String) : CardError(message)
    class Network(cause: Throwable) : CardError("서버에 연결하지 못했습니다", cause)
    class Server(val status: Int, message: String) : CardError(message)
    /** 합치기를 되돌릴 수 없다(기한이 지났거나 이미 되돌림). */
    class MergeUndoUnavailable(message: String) : CardError(message)
}

/** 명함 저장소. 데이터 계층이 서버 통신으로 구현한다. 실패는 CardError로 던진다. */
interface CardRepository {
    suspend fun list(): List<Card>
    suspend fun get(id: String): Card
    /**
     * notes: 처음부터 붙일 메모들(없어도 된다).
     * requestKey가 같은 요청은 서버가 한 번만 처리한다(응답을 못 받아 다시 보낼 때).
     */
    suspend fun create(fields: CardFields, notes: List<NoteDraft>, requestKey: String): Card
    /** expectedVersion: 마지막으로 받은 판 번호. 그사이 다른 곳에서 고쳤으면 ChangedElsewhere로 실패한다. */
    suspend fun update(id: String, changes: CardChanges, expectedVersion: Int): Card
    suspend fun delete(id: String)

    /** 메모 하나를 붙인다. requestKey는 명함 등록과 같은 뜻이다. */
    suspend fun addNote(cardId: String, draft: NoteDraft, requestKey: String): Note
    /** 메모 내용을 고친다. expectedVersion: 마지막으로 받은 메모의 판 번호. */
    suspend fun updateNote(cardId: String, noteId: String, text: String, expectedVersion: Int): Note
    suspend fun deleteNote(cardId: String, noteId: String)

    // --- 같은 사람 명함 합치기 ---

    /** cardId 명함과 같은 사람으로 보이는 내 명함(최대 5장). 자동으로 합치지 않는다. */
    suspend fun mergeCandidates(cardId: String): List<MergeCandidate>
    /** 두 명함을 합친다. requestKey가 같은 요청은 서버가 한 번만 처리한다. 판 번호가 다르면 ChangedElsewhere. */
    suspend fun merge(request: MergeRequest, requestKey: String): MergeResult
    /** 합치기를 되돌린다. 기한이 지났거나 이미 되돌렸으면 CardError.MergeUndoUnavailable. */
    suspend fun undoMerge(mergeId: String, requestKey: String): UndoResult
    /** cardId 명함으로 합친 기록 중 아직 되돌릴 수 있는 것. 최근 것부터. */
    suspend fun undoableMerges(cardId: String): List<MergeRecord>

    // --- 명함 사진 ---
    // 교환으로 받은 명함에는 상대가 공개한 사진의 복사본이 들어 있다. 사용자가 직접 고른 사진도 붙일 수 있다.
    // 시험용 가짜 저장소가 모두 구현하지 않아도 되게 기본 동작을 둔다(사진 없음).

    /** 명함 사진. 없으면 null. 사진 번호는 서버가 실제로 보낸 사진의 번호다(명함 정보를 받은 뒤 바뀌었을 수 있다). */
    suspend fun photo(cardId: String): CardPhotoData? = null

    /** 사진을 붙이거나 바꾸고 새 사진 번호를 돌려준다. 사진이 너무 크거나 형식이 맞지 않으면 CardError.Invalid. */
    suspend fun setPhoto(cardId: String, jpeg: ByteArray): String =
        throw CardError.Server(0, "사진을 올릴 수 없습니다")

    suspend fun deletePhoto(cardId: String) {
        throw CardError.Server(0, "사진을 지울 수 없습니다")
    }
}

/**
 * 등록 요청 고유 번호. 같은 내용을 다시 보내면 같은 번호를 쓰고, 내용이 바뀌면 새 번호를 만든다.
 * 서버는 같은 번호로 다른 내용이 오면 거절하기 때문이다.
 */
class RequestKeys(
    private val memory: RequestKeyMemory = RequestKeyMemory.InMemory(),
    private val newKey: () -> String,
) {
    fun forContent(fields: CardFields, notes: List<NoteDraft> = emptyList()): String =
        forTag(
            contentTag(
                CardField.entries.map { fields[it] } +
                    fields.phones.size.toString() + fields.phones + // 개수를 넣어 전화번호와 메모의 경계를 구분한다
                    notes.flatMap { listOf(it.source.key, it.text) },
            ),
        )

    /** 메모 하나를 붙일 때. 내용이 같으면 같은 번호. */
    fun forNote(cardId: String, draft: NoteDraft): String = forTag(contentTag(listOf("note", cardId, draft.source.key, draft.text)))

    /** 그 밖의 요청(합치기, 되돌리기). parts가 같으면 같은 번호. */
    fun forAction(parts: List<String>): String = forTag(contentTag(listOf("action") + parts))

    /** 요청이 성공했으면 잊는다. 같은 내용을 일부러 한 번 더 보낼 때 새 요청으로 처리되게 하기 위해서다. */
    fun clear() {
        memory.key = null
        memory.contentTag = null
    }

    private fun forTag(tag: String): String {
        val key = memory.key
        if (key != null && tag == memory.contentTag) return key
        return newKey().also { memory.key = it; memory.contentTag = tag }
    }
}

/** 내용이 같은지만 비교하려고 만드는 요약값(SHA-256). 내용 사본을 두 벌 보관하지 않기 위해서다. */
fun contentTag(parts: List<String>): String {
    // 칸 경계가 다른 두 내용이 같은 요약값이 되지 않게 각 칸 앞에 길이를 붙인다
    val text = parts.joinToString("") { "${it.length}:$it" }
    return java.security.MessageDigest.getInstance("SHA-256")
        .digest(text.toByteArray(Charsets.UTF_8))
        .joinToString("") { "%02x".format(it) }
}

/**
 * 마지막 등록 요청 번호와 그때 보낸 내용을 기억하는 곳.
 * 화면 계층은 앱이 정리됐다 다시 떠도 남는 곳(SavedStateHandle)에 둔다.
 * 저장 중에 앱이 정리돼도 같은 번호로 다시 보내 명함이 두 장 생기지 않게 하기 위해서다.
 */
interface RequestKeyMemory {
    var key: String?
    var contentTag: String? // 그 번호로 보낸 내용의 요약값

    class InMemory : RequestKeyMemory {
        override var key: String? = null
        override var contentTag: String? = null
    }
}

/** 서버에서 받은 명함 사진 한 장. photoId가 null이면 서버가 번호를 알려 주지 않은 것이다(캐시에 넣지 않는다). */
class CardPhotoData(val photoId: String?, val jpeg: ByteArray)
