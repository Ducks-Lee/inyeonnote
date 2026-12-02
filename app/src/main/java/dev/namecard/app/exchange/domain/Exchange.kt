package dev.namecard.app.exchange.domain

// 도메인 계층: 명함 교환의 기록(내 전자명함, 공개할 칸, 받은 교환 요청)과 저장소 약속.
// 웹 명함 주소 읽기·만들기 규칙은 WebCardLink.kt, NFC로 주소를 주고받는 규칙은 NfcTag.kt에 있다.

/** 내 전자명함의 칸. wire: 서버와 주고받는 이름. 순서는 화면에 보이는 순서다. */
enum class CardField(val wire: String, val label: String) {
    NAME("name", "이름"),
    COMPANY("company", "회사"),
    DEPARTMENT("department", "부서"),
    TITLE("title", "직함"),
    PHONES("phones", "전화번호"),
    EMAIL("email", "이메일"),
    ADDRESS("address", "주소"),
    WEBSITE("website", "홈페이지"),
    CAREER("career", "주요 경력"),
    INTERESTS("interests", "관심사"),
    ;

    companion object {
        fun of(wire: String): CardField? = entries.firstOrNull { it.wire == wire }

        /** 처음 만들 때 공개하는 칸. */
        val defaultPublic: Set<CardField> = setOf(NAME, COMPANY, TITLE)
    }
}

/** 공개 칸 목록에서 사진을 가리키는 이름. 사진은 글 칸이 아니라 따로 올린다. 기본 공개(올리는 것 자체가 보이려는 선택). */
const val PHOTO_WIRE = "photo"

const val MAX_CAREER = 1000
const val MAX_INTERESTS = 500

/** 전자명함 내용. 빈 칸은 빈 글자(전화번호는 빈 목록). */
data class CardContent(
    val name: String = "",
    val company: String = "",
    val department: String = "",
    val title: String = "",
    val phones: List<String> = emptyList(),
    val email: String = "",
    val address: String = "",
    val website: String = "",
    val career: String = "",
    val interests: String = "",
) {
    fun valueOf(field: CardField): String = when (field) {
        CardField.NAME -> name
        CardField.COMPANY -> company
        CardField.DEPARTMENT -> department
        CardField.TITLE -> title
        CardField.PHONES -> phones.joinToString(", ")
        CardField.EMAIL -> email
        CardField.ADDRESS -> address
        CardField.WEBSITE -> website
        CardField.CAREER -> career
        CardField.INTERESTS -> interests
    }

    /** 보이는 칸만 순서대로(라벨, 값). 빈 칸은 뺀다. */
    fun shownRows(): List<Pair<String, String>> =
        CardField.entries.map { it.label to valueOf(it) }.filter { it.second.isNotBlank() }

    /** 목록에 보일 한 줄 이름. 이름이 없으면 회사. */
    val displayName: String get() = name.ifBlank { company }
}

/** 공개하지 않은 칸을 비운 내용. 서버도 같은 규칙으로 공개 내용을 만든다(화면 미리보기용). */
fun CardContent.onlyPublic(public: Set<CardField>): CardContent = CardContent(
    name = if (CardField.NAME in public) name else "",
    company = if (CardField.COMPANY in public) company else "",
    department = if (CardField.DEPARTMENT in public) department else "",
    title = if (CardField.TITLE in public) title else "",
    phones = if (CardField.PHONES in public) phones else emptyList(),
    email = if (CardField.EMAIL in public) email else "",
    address = if (CardField.ADDRESS in public) address else "",
    website = if (CardField.WEBSITE in public) website else "",
    career = if (CardField.CAREER in public) career else "",
    interests = if (CardField.INTERESTS in public) interests else "",
)

/** 저장 전 검사. 문제가 있으면 사용자에게 보일 문장, 없으면 null. 나머지 칸 규칙은 서버가 명함과 같은 규칙으로 검사한다. */
fun checkMyCard(content: CardContent, public: Set<CardField>): String? {
    if (content.name.isBlank() && content.company.isBlank()) return "이름과 회사 중 하나는 넣어 주세요"
    if (content.career.trim().length > MAX_CAREER) return "주요 경력은 ${MAX_CAREER}자까지 쓸 수 있습니다"
    if (content.interests.trim().length > MAX_INTERESTS) return "관심사는 ${MAX_INTERESTS}자까지 쓸 수 있습니다"
    val shown = content.onlyPublic(public)
    if (shown.name.isBlank() && shown.company.isBlank()) return "이름이나 회사 중 하나는 공개해야 상대 명함 목록에 저장됩니다"
    return null
}

/**
 * 내 전자명함. linkToken: 웹 명함 주소 값(비밀번호처럼 다룬다).
 * photoId: 사진을 올릴 때마다 바뀌는 번호(없으면 null). photoPublic: 사진을 다른 사람에게 보일지.
 */
data class MyCard(
    val content: CardContent,
    val publicFields: Set<CardField>,
    val publicContent: CardContent,
    val linkToken: String,
    val version: Int,
    val photoId: String? = null,
    val photoPublic: Boolean = true,
)

/** 웹 명함 미리보기. isMe: 내 명함 QR을 내가 읽음. hasPhoto: 상대가 공개한 사진이 있음. */
data class CardPreview(val card: CardContent, val isMe: Boolean, val hasPhoto: Boolean = false)

/** 교환 요청이 어떻게 시작됐는지. */
enum class ExchangeChannel(val wire: String) { QR("qr"), LINK("link"), NFC("nfc") }

/** 보낸 교환 요청. cardId: 상대가 먼저 나에게 요청해 두어 바로 교환됐으면 내 명함 목록에 생긴 상대 명함 번호, 아니면 null. */
data class SentExchange(val requestId: String, val cardId: String?)

/** 받은 교환 요청. requesterCard: 요청한 사람이 보낸 공개 명함. */
data class IncomingRequest(
    val id: String,
    val requesterCard: CardContent,
    val channel: String,
    val createdAt: String,
    val expiresAt: String,
    val hasPhoto: Boolean = false, // 요청한 사람이 지금 사진을 공개하고 있음
)

sealed class ExchangeError(message: String, cause: Throwable? = null) : Exception(message, cause) {
    class Network(cause: Throwable) : ExchangeError("서버에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요", cause)
    class Invalid(message: String) : ExchangeError(message)
    class NotFound(message: String) : ExchangeError(message)

    /** 교환하려면 내 전자명함이 먼저 있어야 한다. */
    class MyCardRequired(message: String) : ExchangeError(message)
    class Conflict(val code: String, message: String) : ExchangeError(message)
    class Server(val status: Int, message: String) : ExchangeError(message)
}

interface ExchangeRepository {
    /** 내 전자명함. 아직 없으면 null. */
    suspend fun myCard(): MyCard?

    /** 내 전자명함 저장. expectedVersion이 지금 판과 다르면 Conflict(my_card_changed). photoPublic: 사진 공개 여부. */
    suspend fun saveMyCard(
        content: CardContent,
        publicFields: Set<CardField>,
        expectedVersion: Int?,
        photoPublic: Boolean = true,
    ): MyCard

    /** 내 사진(공개 여부와 상관없이 나에게는 보인다). 없으면 null. */
    suspend fun myPhoto(): ByteArray?

    /** 사진 올리기·바꾸기(정사각형 JPEG). 내 전자명함이 먼저 있어야 한다. 사진 번호만 바뀌고 판 번호는 그대로다. */
    suspend fun uploadPhoto(jpeg: ByteArray): MyCard

    suspend fun deletePhoto(): MyCard

    /** 상대 웹 명함의 사진(공개한 경우만). 없으면 null. */
    suspend fun previewPhoto(token: String): ByteArray?

    /** 받은 교환 요청의 요청한 사람 사진(공개한 경우만). 없으면 null. */
    suspend fun requesterPhoto(requestId: String): ByteArray?

    /** [링크 새로 만들기]: 이전 주소와 QR은 바로 열리지 않는다. */
    suspend fun renewLink(): MyCard

    suspend fun preview(token: String): CardPreview

    /**
     * 교환 요청. 상대가 먼저 나에게 보낸 요청이 있으면 서버가 바로 교환을 끝내고, 내 명함 목록에 생긴 상대 명함 번호를 돌려준다.
     * 그 밖에는(상대 승인을 기다림) cardId가 null이다.
     */
    suspend fun requestExchange(token: String, channel: ExchangeChannel): SentExchange

    /**
     * 내가 보낸 요청이 교환을 마쳤으면(상대가 승인했거나 상대도 나에게 요청해 서로 요청이 됐으면) 내 명함 목록에 생긴
     * 상대 명함 번호. 아직 기다리는 중이거나 목록에 없으면 null.
     */
    suspend fun sentCardId(requestId: String): String?

    suspend fun incoming(): List<IncomingRequest>

    /**
     * 승인. 내 명함 목록에 생긴 상대 명함 번호를 돌려준다.
     * seenExpiresAt: 화면에서 본 요청의 기한. 그사이 상대가 다시 요청해 바뀌었으면 Conflict(exchange_changed).
     */
    suspend fun approve(requestId: String, seenExpiresAt: String? = null): String

    suspend fun reject(requestId: String)
}
