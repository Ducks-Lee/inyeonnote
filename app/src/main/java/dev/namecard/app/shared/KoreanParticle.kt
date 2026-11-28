package dev.namecard.app.shared

/**
 * 목적격 조사 을/를을 붙인다. 마지막 글자에 받침이 있으면 "을", 없으면 "를".
 * 한글이 아닌 글자(영문, 숫자)로 끝나면 읽는 법을 알 수 없어 "을(를)"을 붙인다.
 * 예: "동창" → "동창을", "거래처" → "거래처를", "ABC" → "ABC을(를)"
 */
fun withObjectParticle(word: String): String {
    val last = word.trimEnd().lastOrNull() ?: return word
    if (last !in '가'..'힣') return "${word}을(를)"
    val hasFinal = (last.code - '가'.code) % 28 != 0
    return word + if (hasFinal) "을" else "를"
}
