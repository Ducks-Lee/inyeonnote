package dev.namecard.app.domain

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
    MEMO("memo"),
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
    val memo: String = "", // 펜으로 적은 메모(언제 어디서 만났는지 등)
) {
    operator fun get(field: CardField): String = when (field) {
        CardField.NAME -> name
        CardField.COMPANY -> company
        CardField.DEPARTMENT -> department
        CardField.TITLE -> title
        CardField.EMAIL -> email
        CardField.ADDRESS -> address
        CardField.WEBSITE -> website
        CardField.MEMO -> memo
    }

    fun with(field: CardField, value: String): CardFields = when (field) {
        CardField.NAME -> copy(name = value)
        CardField.COMPANY -> copy(company = value)
        CardField.DEPARTMENT -> copy(department = value)
        CardField.TITLE -> copy(title = value)
        CardField.EMAIL -> copy(email = value)
        CardField.ADDRESS -> copy(address = value)
        CardField.WEBSITE -> copy(website = value)
        CardField.MEMO -> copy(memo = value)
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
        memo = memo.trim(),
    )

    /** 목록에 보일 이름. 이름이 없으면 회사 이름. */
    val displayName: String get() = name.ifBlank { company }
}

data class Card(
    val id: String,
    val fields: CardFields,
    val version: Int, // 서버가 고칠 때마다 1씩 올린다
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

/** 서버 검증에서 걸린 칸. phoneIndex는 전화번호 칸일 때 몇 번째인지(정리한 목록 기준). */
data class FieldProblem(val field: String, val phoneIndex: Int?, val message: String)

/** 명함 저장소에서 날 수 있는 실패. 화면은 이 종류에 따라 다르게 안내한다. */
sealed class CardError(message: String, cause: Throwable? = null) : Exception(message, cause) {
    class Invalid(val problems: List<FieldProblem>, message: String) : CardError(message)
    class ChangedElsewhere(message: String) : CardError(message)
    class NotFound(message: String) : CardError(message)
    class Network(cause: Throwable) : CardError("서버에 연결하지 못했습니다", cause)
    class Server(val status: Int, message: String) : CardError(message)
}

/** 명함 저장소. 데이터 계층이 서버 통신으로 구현한다. 실패는 CardError로 던진다. */
interface CardRepository {
    suspend fun list(): List<Card>
    suspend fun get(id: String): Card
    /** requestKey가 같은 요청은 서버가 한 번만 처리한다(응답을 못 받아 다시 보낼 때). */
    suspend fun create(fields: CardFields, requestKey: String): Card
    suspend fun update(id: String, changes: CardChanges): Card
    suspend fun delete(id: String)
}

/**
 * 등록 요청 고유 번호. 같은 내용을 다시 보내면 같은 번호를 쓰고, 내용이 바뀌면 새 번호를 만든다.
 * 서버는 같은 번호로 다른 내용이 오면 거절하기 때문이다.
 */
class RequestKeys(private val newKey: () -> String) {
    private var lastFields: CardFields? = null
    private var lastKey: String? = null

    fun forContent(fields: CardFields): String {
        val key = lastKey
        if (key != null && fields == lastFields) return key
        return newKey().also { lastKey = it; lastFields = fields }
    }
}
