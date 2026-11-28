package dev.namecard.app.notices.domain

import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.PhoneKind
import dev.namecard.app.cards.domain.phoneKindOf

// 도메인 계층: 공지(여러 사람에게 같은 글 보내기)의 규칙과 진행 상태.
// 앱이 직접 보내지 않는다. 문자는 한 명씩 문자 앱을 열어 주고, 카카오톡은 공유 화면으로 넘긴다.
// 실제로 보냈는지는 앱이 알 수 없어서, 돌아온 뒤 사용자가 보낸 사람을 체크한다.

enum class NoticeChannel { SMS, KAKAO }

/** 공지를 받을 사람. smsNumber: 문자를 보낼 휴대폰 번호. 휴대폰 번호가 없으면 null(문자로는 보낼 수 없다). */
data class NoticeRecipient(val cardId: String, val name: String, val smsNumber: String?)

/** 명함에서 받을 사람을 만든다. 이름은 같은 이름을 구별할 수 있게 회사를 붙인다. 휴대폰 번호가 여럿이면 첫 번호. */
fun noticeRecipientOf(card: Card): NoticeRecipient = NoticeRecipient(
    cardId = card.id,
    name = card.fields.nameWithCompany.ifBlank { "이름 없는 명함" },
    smsNumber = card.fields.phones.map { it.trim() }.firstOrNull { it.isNotEmpty() && phoneKindOf(it) == PhoneKind.MOBILE },
)

/** 공지 글 상한. 문자 앱과 카카오톡 모두 이보다 긴 글은 나눠 보내거나 잘린다. */
const val NOTICE_MAX_LENGTH = 2000

/** 보내기 전에 확인할 것. 문제가 없으면 null. */
fun checkNotice(text: String, recipients: List<NoticeRecipient>, channel: NoticeChannel): String? = when {
    recipients.isEmpty() -> "받을 사람을 한 명 이상 골라 주세요"
    text.isBlank() -> "보낼 글을 써 주세요"
    text.trim().length > NOTICE_MAX_LENGTH -> "글은 ${NOTICE_MAX_LENGTH}자까지 쓸 수 있습니다"
    channel == NoticeChannel.SMS && recipients.none { it.smsNumber != null } ->
        "고른 사람 중 휴대폰 번호가 있는 사람이 없어 문자로 보낼 수 없습니다"
    else -> null
}

/**
 * 보내는 중인 공지.
 * opened: 문자 앱을 열어 준 사람. pending: 문자 앱을 열고 아직 돌아오지 않은 사람.
 * asking: 문자 앱에서 막 돌아와 "보냈나요?"를 물을 사람.
 * sent: 사용자가 보냈다고 체크한 사람. 앱 안에서만 들고 있고 서버에 저장하지 않는다.
 */
data class NoticeSession(
    val channel: NoticeChannel,
    val text: String,
    val recipients: List<NoticeRecipient>,
    val opened: Set<String> = emptySet(),
    val pending: String? = null,
    val asking: String? = null,
    val sent: Set<String> = emptySet(),
    /** 카카오톡 공유 화면을 연 적이 있는지. 돌아오면 보낸 사람을 체크하라고 안내한다. */
    val kakaoOpened: Boolean = false,
) {
    /** 문자를 보낼 수 있는 사람(휴대폰 번호가 있는 사람), 고른 순서. */
    val smsReachable: List<NoticeRecipient> get() = recipients.filter { it.smsNumber != null }

    /** 휴대폰 번호가 없어 문자로 보낼 수 없는 사람. */
    val smsUnreachable: List<NoticeRecipient> get() = recipients.filter { it.smsNumber == null }

    /** 다음에 문자 앱을 열어 줄 사람. 아직 열어 주지 않은 사람 중 첫 사람. 돌아오기를 기다리거나 묻는 중이면 없다. */
    val nextSms: NoticeRecipient?
        get() = if (pending != null || asking != null) null else smsReachable.firstOrNull { it.cardId !in opened }

    val askingRecipient: NoticeRecipient? get() = recipients.firstOrNull { it.cardId == asking }

    /** 카카오톡에서 받을 사람을 찾을 때 볼 이름 목록. 한 줄에 한 명. */
    val kakaoNames: String get() = recipients.joinToString("\n") { it.name }

    /** 문자 앱을 열었다. 돌아오면 보냈는지 묻는다. */
    fun smsOpened(cardId: String): NoticeSession = copy(opened = opened + cardId, pending = cardId)

    /** 문자 앱에서 돌아왔다. 열어 준 사람에게 보냈는지 묻는다. */
    fun returnedFromSms(): NoticeSession = if (pending == null) this else copy(asking = pending, pending = null)

    /** 문자 앱을 열지 못했다. 다시 열 수 있게 되돌린다. */
    fun smsOpenFailed(cardId: String): NoticeSession =
        copy(opened = opened - cardId, pending = pending.takeIf { it != cardId }, asking = asking.takeIf { it != cardId })

    /** "보냈나요?"에 답했다. */
    fun answer(wasSent: Boolean): NoticeSession {
        val id = asking ?: return this
        return copy(asking = null, sent = if (wasSent) sent + id else sent - id)
    }

    /** 보낸 사람 체크를 사용자가 직접 바꾼다(잘못 답했거나 카카오톡으로 보낸 뒤). */
    fun toggleSent(cardId: String): NoticeSession {
        if (recipients.none { it.cardId == cardId }) return this
        return copy(sent = if (cardId in sent) sent - cardId else sent + cardId)
    }

    fun kakaoShareOpened(): NoticeSession = copy(kakaoOpened = true)

    /** 진행 안내 한 줄. 예: "3명 중 2명에게 보냈다고 체크했습니다." */
    val progressText: String get() = "${recipients.size}명 중 ${sent.size}명에게 보냈다고 체크했습니다."
}

/** 받을 사람을 한 번에 고를 관계 분류. label: 보여 줄 이름(세부 분류는 "거래처 > 구매"). cardIds: 그 분류에 든 명함. */
data class NoticeGroup(val id: String, val label: String, val cardIds: Set<String>)

/**
 * 인맥 관리와의 연결. 조립(MainActivity)에서 넘긴다. 공지 기능은 인맥 관리 기능을 직접 모른다.
 * groups: 받을 사람을 고를 분류. logSent: 보냈다고 체크한 사람을 연락 기록(수단 "공지")으로 남긴다.
 * 공지 기록은 마지막 연락일 계산에서 빠진다. entryIds는 명함 번호 → 기록 번호(다시 보내도 한 번만 남게).
 */
interface NoticeRelations {
    suspend fun groups(): List<NoticeGroup>

    suspend fun logSent(entryIds: Map<String, String>)
}
