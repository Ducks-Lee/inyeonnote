package dev.namecard.app.experiment.callerid

import android.content.Context
import java.io.File
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter

// 실험 기록 저장(데이터 계층). 앱 내부 저장소의 글 파일 하나에 한 줄씩 적는다.
// 전화번호 전체는 남기지 않고 끝 네 자리만 남긴다. 실험에 필요한 것은 "번호를 받았는지"뿐이다.

object CallExperimentLog {
    private const val FILE = "caller_id_experiment.log"
    private val TIME = DateTimeFormatter.ofPattern("MM-dd HH:mm:ss")

    @Synchronized
    fun add(context: Context, kind: String, detail: String) {
        val line = "${TIME.format(LocalDateTime.now())} | $kind | $detail\n"
        file(context).appendText(line)
    }

    @Synchronized
    fun read(context: Context): List<String> =
        file(context).takeIf { it.exists() }?.readLines()?.reversed() ?: emptyList() // 최신이 위

    @Synchronized
    fun clear(context: Context) {
        file(context).delete()
    }

    private fun file(context: Context) = File(context.filesDir, FILE)
}

/** 번호를 끝 네 자리만 남기고 가린다. 번호가 없으면 "번호 없음". */
fun maskNumber(number: String?): String {
    val digits = number?.filter { it.isDigit() }.orEmpty()
    return when {
        digits.isEmpty() -> "번호 없음"
        digits.length <= 4 -> "번호 있음(${digits.length}자리)"
        else -> "번호 있음(끝 ${digits.takeLast(4)})"
    }
}
