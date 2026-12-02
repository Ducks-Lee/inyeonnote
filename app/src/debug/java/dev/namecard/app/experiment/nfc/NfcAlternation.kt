package dev.namecard.app.experiment.nfc

import kotlin.random.Random

// 도메인(개발 빌드 전용 실험): 두 폰이 같은 "NFC 교환 (실험)" 화면을 띄웠을 때, 각 폰이 읽는 쪽과 카드 쪽을 무작위 간격으로
// 번갈아 맡는 순서와 한 번의 시도(맞댐 한 번)의 끝을 정한다.
// 안드로이드는 읽기 모드를 켠 폰의 카드 흉내를 끄므로, 두 폰이 같은 순간 같은 역할이면 맞물리지 않는다. 간격을 매번 다르게
// 섞어 어느 순간 한쪽은 읽는 쪽, 다른 쪽은 카드 쪽이 되게 한다.
// 시도의 끝: 성공하거나, 처음 접촉한 뒤 TRIAL_TIMEOUT_MS 안에 성공하지 못하면(실패) 끝난다. 접촉 전에는 끝나지 않는다
// (폰을 떼어 둔 동안은 시도가 아니다). 시간은 부르는 쪽이 넘긴다(단독 시험을 위해).

enum class NfcRole { READER, CARD }

/** 한 구간: 이 역할을 durationMs 동안 맡는다. */
data class NfcPhase(val role: NfcRole, val durationMs: Long)

/** 상대를 알아챈 길. 읽기: 읽는 쪽 구간에 상대를 읽음, 카드: 상대가 이 폰을 읽고 자기 주소를 보냄, 가로챔: 읽기 모드를 끈 틈에 폰 기본 읽기가 상대를 찾음 */
enum class NfcExperimentPath(val label: String) { READ("읽기"), CARD("카드"), DISPATCH("가로챔") }

class NfcAlternation(
    private val random: Random = Random.Default,
    private val readerMs: LongRange = READER_MS,
    private val cardMs: LongRange = CARD_MS,
    private val trialTimeoutMs: Long = TRIAL_TIMEOUT_MS,
) {
    private var role: NfcRole? = null
    private var firstContactAt: Long? = null

    /** 이번 시도에서 역할을 바꾼 횟수(첫 역할은 세지 않음). */
    var switches = 0
        private set

    /** 성공이나 실패로 이번 시도가 끝났는지. */
    var finished = false
        private set

    /** 다음 구간. 첫 구간의 역할은 무작위, 그다음은 번갈아. 시도가 끝났으면 null. */
    fun next(): NfcPhase? {
        if (finished) return null
        val next = when (role) {
            null -> if (random.nextBoolean()) NfcRole.READER else NfcRole.CARD
            NfcRole.READER -> NfcRole.CARD
            NfcRole.CARD -> NfcRole.READER
        }
        if (role != null) switches++
        role = next
        val range = if (next == NfcRole.READER) readerMs else cardMs
        return NfcPhase(next, random.nextLong(range.first, range.last + 1))
    }

    /** 상대 폰과 닿았음을 알린다. 이번 시도의 첫 접촉이면 true. */
    fun touched(nowMs: Long): Boolean {
        if (finished || firstContactAt != null) return false
        firstContactAt = nowMs
        return true
    }

    /** 첫 접촉부터 지금까지(ms). 아직 닿지 않았으면 null. */
    fun sinceContact(nowMs: Long): Long? = firstContactAt?.let { nowMs - it }

    /** 실패로 끝낼 때인지: 닿은 뒤 정한 시간 안에 성공하지 못함. */
    fun expired(nowMs: Long): Boolean = !finished && (sinceContact(nowMs) ?: return false) >= trialTimeoutMs

    /** 실패로 끝낼 때까지 남은 시간(ms). 닿기 전이면 null(끝없이 기다림). */
    fun untilExpiry(nowMs: Long): Long? = sinceContact(nowMs)?.let { (trialTimeoutMs - it).coerceAtLeast(0) }

    /** 성공을 알린다. 이번 시도의 첫 결과면 true(그 뒤 들어온 것은 같은 접촉의 중복이라 버린다). 성공은 곧 접촉이기도 하다. */
    fun succeed(nowMs: Long): Boolean {
        if (finished) return false
        if (firstContactAt == null) firstContactAt = nowMs
        finished = true
        return true
    }

    /** 실패로 끝낸다. 이미 끝났으면 false. */
    fun fail(): Boolean {
        if (finished) return false
        finished = true
        return true
    }

    /** 다음 시도를 처음부터 시작한다. */
    fun restart() {
        role = null
        firstContactAt = null
        switches = 0
        finished = false
    }

    companion object {
        // 바꾸기 쉽게 상수로 둔다. 읽는 쪽은 상대를 찾고 주소를 다 읽기까지(실측 100–200ms) 넉넉히 둔다
        val READER_MS = 200L..500L
        val CARD_MS = 200L..700L

        // 처음 닿은 뒤 이 시간 안에 성공하지 못하면 그 맞댐은 실패로 센다
        const val TRIAL_TIMEOUT_MS = 3000L
    }
}

/**
 * 실험 기록 한 줄. adb logcat으로 세기 쉽게 "실험 " 뒤에 종류, 그 뒤에 칸=값을 띄어 쓴다.
 * 양쪽=예: 이 폰이 상대 주소를 받았고 상대도 내 주소를 받았다(카드 길은 상대가 내 주소를 읽은 뒤에만 자기 주소를 보내므로 늘 예,
 * 읽기·가로챔 길은 내 주소를 보내 상대가 정상 응답했을 때만 예).
 */
object NfcExperimentLog {
    fun started(attempt: Int): String = "실험 시작 시도=$attempt"

    fun touched(attempt: Int, path: NfcExperimentPath): String = "실험 접촉 시도=$attempt 길=${path.label}"

    fun success(attempt: Int, path: NfcExperimentPath, sinceContactMs: Long, switches: Int, bothWays: Boolean): String =
        "실험 성공 시도=$attempt 길=${path.label} 접촉후=${sinceContactMs}ms 바뀜=$switches 양쪽=${if (bothWays) "예" else "아니오"}"

    fun failure(attempt: Int, sinceContactMs: Long, switches: Int): String =
        "실험 실패 시도=$attempt 접촉후=${sinceContactMs}ms 바뀜=$switches"

    fun dispatched(attempt: Int): String = "실험 가로챔 시도=$attempt"
}
