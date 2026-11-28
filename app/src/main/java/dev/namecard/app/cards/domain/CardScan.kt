package dev.namecard.app.cards.domain

// 도메인 계층: 명함 촬영 인식의 자료 형태와 규칙. 안드로이드나 서버 통신 코드를 가져다 쓰지 않는다.

/** 서버로 보내기 전에 줄이는 사진의 긴 변(픽셀). 실측에서 1024와 1600의 인식 결과가 같고 요금은 약 40% 적었다. */
const val SCAN_MAX_EDGE = 1024

/** JPEG 압축 품질. 서버의 사진 줄이기와 같은 값이다. */
const val SCAN_JPEG_QUALITY = 85

/**
 * 인식 결과. 명함으로 저장된 것은 아니다. 입력 화면에 채운 뒤 사용자가 확인하고 저장한다.
 * handwriting: 펜으로 적은 글씨(손글씨 메모로 저장). other: 칸에 넣지 못한 인쇄 글자(일반 메모로 저장).
 * reused: 같은 사진을 다시 보내 서버가 저장해 둔 결과를 돌려줬다(한도와 요금을 쓰지 않음).
 */
data class ScannedCard(
    val scanId: String,
    val fields: CardFields,
    val handwriting: String,
    val other: String,
    val reused: Boolean,
)

/** 명함 사진을 서버로 보내 읽는다. 실패는 CardError로 던진다. */
interface CardScanner {
    /** jpeg: 줄이고 압축한 사진. 응답을 못 받았으면 같은 바이트를 그대로 다시 보내면 서버가 이전 결과를 돌려준다. */
    suspend fun scan(jpeg: ByteArray): ScannedCard
}

/** 고른 사진(주소 문자열)을 읽어 긴 변 SCAN_MAX_EDGE 이하의 JPEG로 만든다. 데이터 계층이 구현한다. */
interface ScanImageReader {
    /** 읽을 수 없는 사진이면 IllegalArgumentException. */
    suspend fun read(uri: String): ByteArray
}

/** 긴 변을 maxEdge 이하로 줄인 크기. 이미 작으면 그대로. */
fun scaledSize(width: Int, height: Int, maxEdge: Int = SCAN_MAX_EDGE): Pair<Int, Int> {
    require(width > 0 && height > 0) { "사진 크기가 잘못됐습니다" }
    val longEdge = maxOf(width, height)
    if (longEdge <= maxEdge) return width to height
    val ratio = maxEdge.toDouble() / longEdge
    return maxOf(1, Math.round(width * ratio).toInt()) to maxOf(1, Math.round(height * ratio).toInt())
}

/**
 * 사진을 읽을 때 건너뛸 배율(2의 거듭제곱). 긴 변이 maxEdge의 두 배 이상일 때만 건너뛴다.
 * 큰 사진(예: 4000×3000)을 원래 크기로 다 읽어 메모리가 모자라지 않게 하고, 마지막 줄이기는 따로 한다.
 */
fun decodeSampleSize(width: Int, height: Int, maxEdge: Int = SCAN_MAX_EDGE): Int {
    var sample = 1
    while (maxOf(width, height) / (sample * 2) >= maxEdge) sample *= 2
    return sample
}

/**
 * 인식 결과를 입력 칸에 채운다. 사용자가 이미 적은 칸이라도 결과에 값이 있으면 결과로 바꾼다(촬영 버튼을 누른 뜻).
 * 결과가 빈 칸은 사용자가 적은 값을 그대로 둔다. 전화번호는 결과에 하나라도 있으면 목록 전체를 바꾼다.
 */
fun fillFromScan(form: CardFields, scanned: CardFields): CardFields {
    var filled = form
    CardField.entries.forEach { field ->
        val value = scanned[field].trim()
        if (value.isNotEmpty()) filled = filled.with(field, value)
    }
    val phones = scanned.phones.map { it.trim() }.filter { it.isNotEmpty() }
    return if (phones.isNotEmpty()) filled.copy(phones = phones) else filled
}

/** 일반 메모 칸에 칸 밖 글자를 붙인다. 이미 들어 있으면(같은 사진을 다시 읽음) 또 붙이지 않는다. */
fun appendOtherText(note: String, other: String): String {
    val extra = other.trim()
    if (extra.isEmpty() || note.contains(extra)) return note
    return if (note.isBlank()) extra else note.trimEnd() + "\n" + extra
}

/** 같은 사진을 다시 보내 볼 만한 실패인지. 연결 끊김과 서버 쪽 일시 오류만 다시 시도한다. */
fun scanRetryable(error: CardError): Boolean = when (error) {
    is CardError.Network -> true
    is CardError.Server -> error.status == 409 || error.status == 502 || error.status == 504
    else -> false
}
