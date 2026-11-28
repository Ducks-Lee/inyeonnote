package dev.namecard.app.relations.domain

import java.time.LocalDate

// 도메인 계층: 인맥 관리의 기록(관계 분류, 연락 기록, 알림 설정, 명함별 연락 숫자)과 저장소 약속.
// 알림 대상 계산 규칙은 RelationRules.kt에 있다. 원본은 서버에 두고, 폰은 하루 한 번 계산 자료를 받아 계산한다.

const val DEFAULT_INTERVAL_DAYS = 90
const val MIN_INTERVAL_DAYS = 1
const val MAX_INTERVAL_DAYS = 3650
const val MAX_GROUP_NAME = 40
const val SNOOZE_DAYS = 7L

/** 연락 수단. wire: 서버와 주고받는 이름. */
enum class ContactChannel(val wire: String, val label: String) {
    CALL("call", "전화"),
    SMS("sms", "문자"),
    EMAIL("email", "이메일"),
    KAKAO("kakao", "카카오톡"),
    MEET("meet", "만남"),
    OTHER("other", "기타"),
    NOTICE("notice", "공지"),
    EXCHANGE("exchange", "명함 교환"),
    ;

    companion object {
        fun of(wire: String): ContactChannel = entries.firstOrNull { it.wire == wire } ?: OTHER

        /** [연락함]으로 직접 고를 수 있는 수단(공지는 공지 화면에서만 남는다). */
        val manual: List<ContactChannel> = listOf(CALL, SMS, EMAIL, KAKAO, MEET, OTHER)
    }
}

/** 기록이 어디서 왔는지. BUTTON: 명함 화면 버튼, MANUAL: [연락함], NOTICE: 공지 보낸 사람 체크, EXCHANGE: 명함 교환을 마침. */
enum class ContactSource(val wire: String) {
    BUTTON("button"),
    MANUAL("manual"),
    NOTICE("notice"),
    EXCHANGE("exchange"),
    ;

    companion object {
        fun of(wire: String): ContactSource = entries.firstOrNull { it.wire == wire } ?: MANUAL
    }
}

/** 알림 켜짐 설정. FOLLOW: 위 단계(분류, 기본값)를 따름. */
enum class NotifySetting(val wire: String, val label: String) {
    FOLLOW("follow", "따름"),
    ON("on", "켬"),
    OFF("off", "끔"),
    ;

    companion object {
        fun of(wire: String): NotifySetting = entries.firstOrNull { it.wire == wire } ?: FOLLOW
    }
}

/** 관계 분류. parentId가 없으면 큰 분류, 있으면 세부 분류(두 단계까지). */
data class RelationGroup(
    val id: String,
    val parentId: String?,
    val name: String,
    val sortOrder: Int,
    val intervalDays: Int? = null,
    val notify: NotifySetting = NotifySetting.FOLLOW,
)

data class RelationPreferences(
    val enabled: Boolean = false,
    val defaultIntervalDays: Int = DEFAULT_INTERVAL_DAYS,
    val enabledOn: LocalDate? = null,
)

/** 사람별 알림 설정. 모두 비어 있으면(따름) 분류와 기본값을 따른다. */
data class PersonSetting(
    val intervalDays: Int? = null,
    val notify: NotifySetting = NotifySetting.FOLLOW,
    val snoozeUntil: LocalDate? = null,
)

data class ContactLog(
    val id: String,
    val cardId: String,
    val contactedOn: LocalDate,
    val channel: ContactChannel,
    val source: ContactSource,
)

/** 명함 화면에 보일 숫자. 수단별 횟수의 이름은 서버와 같다(회의는 "meeting"). 공지는 횟수와 마지막 연락일에서 뺀다. */
data class CardStats(
    val lastContactOn: LocalDate? = null,
    val meetingCount: Int = 0,
    val contacts3m: Map<String, Int> = emptyMap(),
    val contacts12m: Map<String, Int> = emptyMap(),
    val noticeCount: Int = 0,
)

data class CardRelation(
    val cardId: String,
    val groupIds: List<String>,
    val stats: CardStats,
    val setting: PersonSetting,
    val recentLogs: List<ContactLog>,
)

/** 알림 계산 자료의 명함 한 장. */
data class DigestCard(
    val cardId: String,
    val name: String,
    val company: String,
    val createdOn: LocalDate,
    val groupIds: List<String>,
    val lastContactOn: LocalDate?,
    val setting: PersonSetting,
)

/** 폰이 알림 대상과 "오래 연락 안 한 사람" 목록을 계산할 자료. today: 서버가 본 오늘(한국 날짜). */
data class Digest(
    val today: LocalDate,
    val preferences: RelationPreferences,
    val groups: List<RelationGroup>,
    val cards: List<DigestCard>,
)

/** 기록 요청 한 줄. id는 폰이 만든다(다시 보내도 서버에 한 번만 남는다). */
data class ContactEntry(
    val id: String,
    val cardId: String,
    val contactedOn: LocalDate,
    val channel: ContactChannel,
    val source: ContactSource,
)

/** 사람별 설정 고치기. 보낸 것만 바뀐다. clear…가 참이면 그 설정을 지운다(따름으로). */
data class SettingChange(
    val intervalDays: Int? = null,
    val clearInterval: Boolean = false,
    val notify: NotifySetting? = null,
    val snoozeUntil: LocalDate? = null,
    val clearSnooze: Boolean = false,
)

data class GroupChange(
    val name: String? = null,
    val intervalDays: Int? = null,
    val clearInterval: Boolean = false,
    val notify: NotifySetting? = null,
)

/** 인맥 관리 요청 실패. message는 사용자에게 그대로 보여 줄 수 있는 문장이다. */
sealed class RelationError(message: String, cause: Throwable? = null) : Exception(message, cause) {
    class Network(cause: Throwable) : RelationError("서버에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요", cause)
    class Invalid(message: String) : RelationError(message)
    class NotFound(message: String) : RelationError(message)
    class Server(val status: Int, message: String) : RelationError(message)
}

/** 분류 목록과 기본 설정. cardCounts: 분류별로 붙은 명함 수(세부 분류는 자기 수만). */
data class GroupsInfo(
    val preferences: RelationPreferences,
    val groups: List<RelationGroup>,
    val cardCounts: Map<String, Int>,
)

interface RelationRepository {
    suspend fun digest(): Digest

    /** 처음 부르면 서버가 기본 분류 목록을 만든다. */
    suspend fun groups(): GroupsInfo

    suspend fun cardRelation(cardId: String): CardRelation

    suspend fun addGroup(name: String, parentId: String?): RelationGroup

    suspend fun updateGroup(id: String, change: GroupChange): RelationGroup

    suspend fun deleteGroup(id: String)

    suspend fun setCardGroups(cardId: String, groupIds: List<String>): List<String>

    suspend fun addContacts(entries: List<ContactEntry>): List<ContactLog>

    suspend fun deleteContact(id: String)

    suspend fun updateSetting(cardId: String, change: SettingChange): PersonSetting

    suspend fun updatePreferences(enabled: Boolean? = null, defaultIntervalDays: Int? = null): RelationPreferences
}

/** 알림 시각(폰 안에만 둔다). 바꾸면 다음 검사부터 그 시각으로 돈다. */
interface ReminderTime {
    val time: java.time.LocalTime

    fun changeTime(newTime: java.time.LocalTime)
}
