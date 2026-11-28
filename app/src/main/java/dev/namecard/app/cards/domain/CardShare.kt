package dev.namecard.app.cards.domain

// 도메인 계층: 명함을 폰 연락처 추가 화면에 넘길 값, 다른 앱에서 받은 글을 메모로 바꾸는 규칙, 메모 공유 글.
// 안드로이드 코드는 가져다 쓰지 않는다. 연락처 화면을 여는 일은 화면 계층이 한다.

/** 연락처에 넣을 전화번호 종류. 휴대폰 번호는 문자를 받을 수 있어 따로 구분한다. */
enum class PhoneKind { MOBILE, WORK }

data class ContactPhone(val number: String, val kind: PhoneKind)

/**
 * 폰 연락처 추가 화면에 채울 값. 저장은 사용자가 연락처 화면에서 직접 한다.
 * 메모는 넣지 않는다. 메모는 개인 기록이라, 구글 주소록으로 동기화되어 다른 곳에 퍼지지 않게 하기 위해서다.
 */
data class ContactDraft(
    val name: String,
    val company: String,
    val jobTitle: String,
    val phones: List<ContactPhone>,
    val email: String,
    val address: String,
    val website: String,
)

/** 명함 값으로 연락처 추가 화면에 채울 값을 만든다. 연락처에는 부서 칸이 없어 직함 앞에 붙인다. */
fun contactDraftOf(fields: CardFields): ContactDraft {
    val f = fields.normalized()
    return ContactDraft(
        name = f.name,
        company = f.company,
        jobTitle = listOf(f.department, f.title).filter { it.isNotEmpty() }.joinToString(" "),
        phones = f.phones.map { ContactPhone(it, phoneKindOf(it)) },
        email = f.email,
        address = f.address,
        website = f.website,
    )
}

/**
 * 한국 휴대폰 번호(010, 011, 016, 017, 018, 019로 시작)면 MOBILE, 아니면 WORK.
 * +82 국가번호는 국내 형식으로 바꿔 본다. 하이픈, 공백, 괄호, 점은 무시한다.
 */
fun phoneKindOf(number: String): PhoneKind {
    val digits = koreanDigits(number)
    return if (MOBILE_PREFIX.matches(digits)) PhoneKind.MOBILE else PhoneKind.WORK
}

private val MOBILE_PREFIX = Regex("^01[016789]\\d{7,8}$")

/** 숫자만 남기고, +82로 시작하면 앞자리를 0으로 바꾼다. 예: "+82 10-0234-5678" → "01002345678". */
private fun koreanDigits(number: String): String {
    val trimmed = number.trim()
    if (trimmed.startsWith("+82")) {
        val rest = trimmed.removePrefix("+82").filter { it.isDigit() }.removePrefix("0")
        return "0$rest"
    }
    return trimmed.filter { it.isDigit() }
}

/** 다른 앱에서 [보내기]로 받은 글을 몇 자까지 받을지. 메모 상한(2000자)보다 넉넉히 받아 사용자가 줄여 저장하게 한다. */
const val INCOMING_TEXT_LIMIT = 10_000

/**
 * 다른 앱에서 [보내기]로 받은 제목과 글을 메모에 채울 글로 바꾼다. 둘 다 비면 null.
 * 글이 제목으로 시작하면 제목을 다시 붙이지 않는다(노트 앱은 제목을 글 첫 줄에도 넣는 경우가 있다).
 * 너무 길면 INCOMING_TEXT_LIMIT까지만 받는다. 이모지처럼 두 칸을 쓰는 글자가 잘리지 않게 자른다.
 */
fun incomingNoteText(subject: String?, text: String?): String? {
    val body = text?.trim().orEmpty()
    val title = subject?.trim().orEmpty()
    val combined = when {
        body.isEmpty() -> title
        title.isEmpty() || body.startsWith(title) -> body
        else -> "$title\n$body"
    }
    if (combined.isEmpty()) return null
    if (combined.length <= INCOMING_TEXT_LIMIT) return combined
    val cut = if (combined[INCOMING_TEXT_LIMIT - 1].isHighSurrogate()) INCOMING_TEXT_LIMIT - 1 else INCOMING_TEXT_LIMIT
    return combined.substring(0, cut)
}

/** 메모를 다른 앱으로 보낼 글. 메모 글만 보낸다(명함 내용과 메모 출처, 시각은 넣지 않는다). */
fun noteShareText(note: Note): String = note.text.trim()
