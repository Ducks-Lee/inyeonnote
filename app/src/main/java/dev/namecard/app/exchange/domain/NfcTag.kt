package dev.namecard.app.exchange.domain

// 도메인 계층: NFC로 웹 명함 주소를 주고받는 규칙.
// 보내는 폰은 NFC 태그(NFC Forum Type 4 태그)인 것처럼 답하고(카드 흉내, HCE), 받는 폰은 태그를 읽듯이 읽는다.
// 태그 안에는 웹 명함 주소 하나를 담은 NDEF 메시지(주소 기록 하나)만 둔다.
// 안드로이드 기능에 기대지 않는 바이트 규칙만 여기에 두어 단위 시험으로 확인한다.

/** NDEF 태그 앱 번호(AID). 표준 번호라 명함 앱이 없는 폰의 기본 태그 읽기로도 주소가 읽힌다. */
val NDEF_AID: ByteArray = hex("D2760000850101")

/**
 * 명함 앱 전용 태그 앱 번호(F0으로 시작하는 자체 번호). 받는 폰은 이 번호로 먼저 고른다.
 * 어떤 폰(예: 샤오미 POCO X6 Pro)은 표준 NDEF 번호를 앱이 아니라 NFC 칩 안의 빈 태그로 보내서,
 * 그 폰이 보내는 쪽이면 표준 번호로는 "비어있는 태그"만 읽힌다. 전용 번호는 앱으로 온다.
 */
val APP_AID: ByteArray = hex("F04E414D4543415244") // F0 + "NAMECARD"
private val CC_FILE = hex("E103")
private val NDEF_FILE = hex("E104")

val SW_OK: ByteArray = hex("9000")
val SW_NOT_FOUND: ByteArray = hex("6A82")
val SW_WRONG_PARAMS: ByteArray = hex("6B00")
val SW_UNSUPPORTED: ByteArray = hex("6D00")

// NDEF 주소 기록의 앞부분 줄임 번호(NFC Forum URI RTD). 자주 쓰는 것만
private val URI_PREFIXES = listOf(
    "" to 0x00,
    "http://www." to 0x01,
    "https://www." to 0x02,
    "http://" to 0x03,
    "https://" to 0x04,
)

internal fun hex(text: String): ByteArray = ByteArray(text.length / 2) { text.substring(it * 2, it * 2 + 2).toInt(16).toByte() }

object NdefUri {
    /** 주소 하나를 담은 NDEF 메시지(짧은 기록 하나). */
    fun message(uri: String): ByteArray {
        val (prefix, code) = URI_PREFIXES.filter { uri.startsWith(it.first) }.maxBy { it.first.length }
        val payload = byteArrayOf(code.toByte()) + uri.removePrefix(prefix).toByteArray(Charsets.UTF_8)
        require(payload.size <= 255) { "주소가 너무 깁니다" }
        // 머리: MB=1, ME=1, SR=1, TNF=1(well-known) → 0xD1. 형식 길이 1, 내용 길이, 형식 'U'
        return byteArrayOf(0xD1.toByte(), 0x01, payload.size.toByte(), 'U'.code.toByte()) + payload
    }

    /** NDEF 메시지에서 첫 주소 기록을 읽는다. 없거나 모양이 틀리면 null. */
    fun firstUri(message: ByteArray): String? {
        var i = 0
        while (i < message.size) {
            val header = message[i].toInt() and 0xFF
            val shortRecord = header and 0x10 != 0
            val hasId = header and 0x08 != 0
            val tnf = header and 0x07
            if (i + 2 > message.size) return null
            val typeLength = message[i + 1].toInt() and 0xFF
            var p = i + 2
            val payloadLength: Int
            if (shortRecord) {
                if (p + 1 > message.size) return null
                payloadLength = message[p].toInt() and 0xFF
                p += 1
            } else {
                if (p + 4 > message.size) return null
                payloadLength = ((message[p].toInt() and 0xFF) shl 24) or ((message[p + 1].toInt() and 0xFF) shl 16) or
                    ((message[p + 2].toInt() and 0xFF) shl 8) or (message[p + 3].toInt() and 0xFF)
                p += 4
            }
            val idLength = if (hasId) (message.getOrNull(p)?.toInt() ?: return null) and 0xFF else 0
            if (hasId) p += 1
            if (payloadLength < 0 || p + typeLength + idLength + payloadLength > message.size) return null
            val type = message.copyOfRange(p, p + typeLength)
            p += typeLength + idLength
            val payload = message.copyOfRange(p, p + payloadLength)
            if (tnf == 0x01 && type.contentEquals(byteArrayOf('U'.code.toByte())) && payload.isNotEmpty()) {
                val prefix = URI_PREFIXES.firstOrNull { it.second == (payload[0].toInt() and 0xFF) }?.first ?: return null
                return prefix + String(payload, 1, payload.size - 1, Charsets.UTF_8)
            }
            if (header and 0x40 != 0) return null // 마지막 기록인데 주소가 없음
            i = p + payloadLength
        }
        return null
    }
}

/**
 * NFC 태그 흉내. 받는 폰이 보내는 명령(APDU)에 Type 4 태그처럼 답한다.
 * 순서: 태그 앱 고르기 → CC 파일 고르고 읽기 → NDEF 파일 고르고 읽기.
 * 읽기만 허락한다(쓰기 명령은 지원하지 않음).
 */
class Type4TagEmulator(ndefMessage: ByteArray) {
    private val ndefFile: ByteArray = byteArrayOf((ndefMessage.size shr 8).toByte(), ndefMessage.size.toByte()) + ndefMessage
    private val ccFile: ByteArray = hex("000F") + // CC 길이 15
        hex("20") + // 규격 2.0
        hex("003B") + // 한 번에 읽을 수 있는 최대 길이
        hex("0034") + // 한 번에 쓸 수 있는 최대 길이
        hex("0406") + NDEF_FILE + // NDEF 파일 정보
        byteArrayOf((MAX_NDEF_FILE shr 8).toByte(), MAX_NDEF_FILE.toByte()) +
        hex("00") + // 읽기 허락
        hex("FF") // 쓰기 안 됨

    private var appSelected = false
    private var selected: ByteArray? = null

    fun process(apdu: ByteArray): ByteArray {
        if (apdu.size < 4) return SW_UNSUPPORTED
        val cla = apdu[0].toInt() and 0xFF
        val ins = apdu[1].toInt() and 0xFF
        val p1 = apdu[2].toInt() and 0xFF
        val p2 = apdu[3].toInt() and 0xFF
        if (cla != 0x00) return SW_UNSUPPORTED
        return when (ins) {
            0xA4 -> select(p1, p2, apdu)
            0xB0 -> read(p1, p2, apdu)
            else -> SW_UNSUPPORTED
        }
    }

    private fun select(p1: Int, p2: Int, apdu: ByteArray): ByteArray {
        if (apdu.size < 5) return SW_WRONG_PARAMS
        val lc = apdu[4].toInt() and 0xFF
        if (apdu.size < 5 + lc) return SW_WRONG_PARAMS
        val data = apdu.copyOfRange(5, 5 + lc)
        if (p1 == 0x04) { // 앱 번호로 고르기
            appSelected = data.contentEquals(APP_AID) || data.contentEquals(NDEF_AID)
            selected = null
            return if (appSelected) SW_OK else SW_NOT_FOUND
        }
        if (p1 == 0x00 && p2 == 0x0C && appSelected) { // 파일 번호로 고르기
            selected = when {
                data.contentEquals(CC_FILE) -> ccFile
                data.contentEquals(NDEF_FILE) -> ndefFile
                else -> null
            }
            return if (selected != null) SW_OK else SW_NOT_FOUND
        }
        return SW_NOT_FOUND
    }

    private fun read(p1: Int, p2: Int, apdu: ByteArray): ByteArray {
        val file = selected ?: return SW_NOT_FOUND
        val offset = (p1 shl 8) or p2
        val le = if (apdu.size >= 5) (apdu[4].toInt() and 0xFF).let { if (it == 0) 256 else it } else 256
        if (offset > file.size) return SW_WRONG_PARAMS
        val end = minOf(file.size, offset + le)
        return file.copyOfRange(offset, end) + SW_OK
    }

    companion object {
        const val MAX_NDEF_FILE = 0x0400
    }
}

/**
 * 받는 쪽: Type 4 태그(또는 그것을 흉내 내는 폰)에서 NDEF 메시지를 읽는다.
 * transceive는 명령을 보내고 답을 받는 함수(안드로이드 IsoDep.transceive). 실패하면 null.
 */
object Type4TagReader {
    private const val CHUNK = 0x3B

    /** 받는 폰이 고르는 순서. 전용 번호로 먼저 고르고, 없으면(실제 NFC 태그나 옛 판 앱) 표준 NDEF 번호로 고른다. */
    val AIDS: List<ByteArray> = listOf(APP_AID, NDEF_AID)

    fun readNdef(aids: List<ByteArray> = AIDS, transceive: (ByteArray) -> ByteArray): ByteArray? {
        if (aids.none { selectApp(transceive, it) }) return null
        if (!ok(transceive(hex("00A4000C02") + NDEF_FILE))) return null
        val head = transceive(hex("00B0000002"))
        if (!ok(head) || head.size < 4) return null
        val length = ((head[0].toInt() and 0xFF) shl 8) or (head[1].toInt() and 0xFF)
        if (length == 0 || length > Type4TagEmulator.MAX_NDEF_FILE) return null
        val out = java.io.ByteArrayOutputStream()
        var offset = 2
        while (out.size() < length) {
            val want = minOf(CHUNK, length - out.size())
            val answer = transceive(byteArrayOf(0x00, 0xB0.toByte(), (offset shr 8).toByte(), offset.toByte(), want.toByte()))
            if (!ok(answer) || answer.size <= 2) return null
            out.write(answer, 0, answer.size - 2)
            offset += answer.size - 2
        }
        return out.toByteArray().copyOf(length)
    }

    private fun selectApp(transceive: (ByteArray) -> ByteArray, aid: ByteArray): Boolean =
        ok(transceive(byteArrayOf(0x00, 0xA4.toByte(), 0x04, 0x00, aid.size.toByte()) + aid + byteArrayOf(0x00)))

    private fun ok(answer: ByteArray): Boolean =
        answer.size >= 2 && answer[answer.size - 2] == SW_OK[0] && answer[answer.size - 1] == SW_OK[1]
}
