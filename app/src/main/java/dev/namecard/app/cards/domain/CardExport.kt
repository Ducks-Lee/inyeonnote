package dev.namecard.app.cards.domain

import java.time.LocalDateTime
import java.time.format.DateTimeFormatter

// 도메인 계층: 명함을 내보낼 파일 내용(CSV, VCF)을 만든다. 안드로이드 코드를 가져다 쓰지 않아 단독으로 시험할 수 있다.

/** 내보낼 파일 형식. */
enum class ExportFormat(val extension: String, val mimeType: String) {
    CSV("csv", "text/csv"), // 엑셀에서 여는 표 파일
    VCF("vcf", "text/x-vcard"), // 연락처 파일(vCard 3.0)
}

/** 만든 파일 하나. count는 파일에 들어간 명함 수. */
class ExportFile(val fileName: String, val format: ExportFormat, val bytes: ByteArray, val count: Int)

/** 명함 목록으로 내보낼 파일을 만든다. 메모는 includeNotes가 켜졌을 때만 넣는다. */
fun buildExport(cards: List<Card>, format: ExportFormat, includeNotes: Boolean, now: LocalDateTime): ExportFile {
    val text = when (format) {
        ExportFormat.CSV -> CardCsv.build(cards, includeNotes)
        ExportFormat.VCF -> CardVcf.build(cards, includeNotes)
    }
    val name = "namecard-${now.format(DateTimeFormatter.ofPattern("yyyyMMdd-HHmm"))}.${format.extension}"
    return ExportFile(name, format, text.toByteArray(Charsets.UTF_8), cards.size)
}

/** 메모 여러 개를 한 칸에 줄바꿈으로 잇는다(만든 순서). */
private fun notesText(card: Card): String = card.notes.joinToString("\n") { it.text }

/** 열 구성이 고정된 CSV. 다시 가져오기 기능을 만들 때 같은 열을 그대로 쓴다. */
object CardCsv {
    const val MAX_PHONES = 10

    /** 엑셀이 UTF-8로 읽도록 파일 맨 앞에 붙이는 표시(BOM). 없으면 한글이 깨진다. */
    const val BOM = "﻿"

    fun header(includeNotes: Boolean): List<String> =
        listOf("이름", "회사", "부서", "직함") +
            (1..MAX_PHONES).map { "전화$it" } +
            listOf("이메일", "주소", "홈페이지") +
            (if (includeNotes) listOf("메모") else emptyList())

    fun build(cards: List<Card>, includeNotes: Boolean): String {
        val rows = mutableListOf(header(includeNotes))
        for (card in cards) {
            val f = card.fields
            val phones = f.phones.take(MAX_PHONES)
            rows += listOf(f.name, f.company, f.department, f.title) +
                (0 until MAX_PHONES).map { phones.getOrElse(it) { "" } } +
                listOf(f.email, f.address, f.website) +
                (if (includeNotes) listOf(notesText(card)) else emptyList())
        }
        return BOM + rows.joinToString("") { row -> row.joinToString(",") { cell(it) } + "\r\n" }
    }

    /** 모든 칸을 큰따옴표로 감싸고, 값 안의 큰따옴표는 두 번 쓴다. 수식으로 실행될 수 있는 값은 막는다. */
    fun cell(value: String): String = "\"" + guardFormula(value).replace("\"", "\"\"") + "\""

    // 엑셀과 구글 시트가 수식으로 읽는 첫 글자. 전각 기호도 엑셀이 반각으로 바꿔 읽는 경우가 있어 함께 막는다
    private val formulaStarts = setOf('=', '+', '-', '@', '\t', '\r', '\n', '＝', '＋', '－', '＠')

    /**
     * 남이 만든 명함 값이 파일에 들어오므로, 수식으로 실행될 수 있는 값 앞에 작은따옴표를 붙여 글자로 만든다.
     * 앞의 공백(전각 공백, 줄바꿈 없는 공백 포함)을 건너뛰고 수식 기호가 나오는 값도 막는다.
     */
    fun guardFormula(value: String): String {
        if (value.isEmpty()) return value
        val first = value.first()
        val firstVisible = value.trimStart { it.isWhitespace() || Character.isSpaceChar(it) }.firstOrNull()
        val dangerous = first in formulaStarts || (firstVisible != null && firstVisible in formulaStarts)
        return if (dangerous) "'$value" else value
    }
}

/**
 * vCard 3.0(RFC 2426). 안드로이드 연락처 앱과 구글 연락처가 모두 읽는 판이다.
 * 명함 여러 장을 한 파일에 이어 쓴다. 줄 끝은 CRLF, 75바이트에서 줄을 접는다.
 */
object CardVcf {
    private const val MAX_LINE_BYTES = 75

    fun build(cards: List<Card>, includeNotes: Boolean): String = buildString {
        for (card in cards) appendCard(card, includeNotes)
    }

    private fun StringBuilder.appendCard(card: Card, includeNotes: Boolean) {
        val f = card.fields
        val lines = mutableListOf("BEGIN:VCARD", "VERSION:3.0")
        // 전체 이름(FN)은 3.0에서 필수다. 이름이 없으면 회사, 그것도 없으면 이메일이나 전화번호로 채운다
        val fullName = f.name.ifBlank { f.company }.ifBlank { f.email }.ifBlank { f.phones.firstOrNull().orEmpty() }
        lines += "FN:" + escapeText(fullName)
        // 나눈 이름(N)도 3.0에서 필수다. 한국 이름은 성과 이름을 자동으로 나누면 틀리기 쉬워 이름 전체를 이름 칸에 넣는다
        lines += "N:;" + escapeText(f.name) + ";;;"
        if (f.company.isNotBlank() || f.department.isNotBlank()) {
            lines += "ORG:" + escapeText(f.company) + (if (f.department.isNotBlank()) ";" + escapeText(f.department) else "")
        }
        if (f.title.isNotBlank()) lines += "TITLE:" + escapeText(f.title)
        for (phone in f.phones) lines += "TEL;TYPE=${phoneType(phone)}:" + escapeText(phone)
        if (f.email.isNotBlank()) lines += "EMAIL;TYPE=INTERNET:" + escapeText(f.email)
        // 주소는 나누지 않고 거리 칸(세 번째)에 통째로 넣는다
        if (f.address.isNotBlank()) lines += "ADR;TYPE=WORK:;;" + escapeText(f.address) + ";;;;"
        // 홈페이지는 주소(URI) 값이라 글자 바꿔 적기 대신 주소에 들어갈 수 없는 글자를 %로 적는다
        if (f.website.isNotBlank()) lines += "URL:" + uriValue(f.website)
        if (includeNotes && card.notes.isNotEmpty()) lines += "NOTE:" + escapeText(notesText(card))
        lines += "END:VCARD"
        for (line in lines) fold(line).forEach { append(it).append("\r\n") }
    }

    /**
     * 한국 휴대폰 번호(010, 011, 016–019, +82 10 등)는 휴대폰, 그 밖의 국내 번호(지역번호, 대표번호 1588 등)는 회사 전화로 적는다.
     * 해외 번호는 휴대폰인지 알 수 없어 일반 전화(VOICE)로 적는다.
     */
    fun phoneType(phone: String): String {
        val raw = phone.filter { it.isDigit() }
        val international = phone.trimStart().startsWith("+") || raw.startsWith("00")
        val digits = if (raw.startsWith("00")) raw.drop(2) else raw
        val national = when {
            international && digits.startsWith("82") -> "0" + digits.removePrefix("82").removePrefix("0")
            international -> return "VOICE"
            else -> digits
        }
        return if (Regex("^01[016789]").containsMatchIn(national)) "CELL" else "WORK"
    }

    /** 홈페이지 주소 값: 공백과 제어 문자처럼 주소에 들어갈 수 없는 글자를 %로 바꿔 적는다. */
    fun uriValue(value: String): String = buildString {
        for (c in value.trim()) {
            if (c.isWhitespace() || c.isISOControl()) append("%%%02X".format(c.code and 0xFF)) else append(c)
        }
    }

    /** 글자 값 바꿔 적기: 역슬래시, 줄바꿈, 쉼표, 세미콜론. */
    fun escapeText(value: String): String = buildString {
        var i = 0
        while (i < value.length) {
            when (val c = value[i]) {
                '\\' -> append("\\\\")
                ',' -> append("\\,")
                ';' -> append("\\;")
                '\r' -> {
                    append("\\n")
                    if (i + 1 < value.length && value[i + 1] == '\n') i++
                }
                '\n' -> append("\\n")
                else -> append(c)
            }
            i++
        }
    }

    /**
     * 75바이트를 넘는 줄을 접는다. 이어지는 줄은 공백 한 칸으로 시작한다.
     * 한글(UTF-8 3바이트)이나 이모지(4바이트)를 중간에서 자르지 않도록 글자 단위로 센다.
     */
    fun fold(line: String): List<String> {
        val out = mutableListOf<String>()
        val current = StringBuilder()
        var bytes = 0
        var limit = MAX_LINE_BYTES
        var i = 0
        while (i < line.length) {
            val cp = line.codePointAt(i)
            val len = Character.charCount(cp)
            val cpBytes = String(Character.toChars(cp)).toByteArray(Charsets.UTF_8).size
            if (bytes + cpBytes > limit) {
                out += current.toString()
                current.setLength(0)
                current.append(' ')
                bytes = 1
                limit = MAX_LINE_BYTES
            }
            current.appendCodePoint(cp)
            bytes += cpBytes
            i += len
        }
        out += current.toString()
        return out
    }
}
