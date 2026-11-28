package dev.namecard.app.cards.domain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.LocalDateTime

class CardExportTest {
    private fun note(text: String) = Note("n-$text", text, NoteSource.TYPED, Instant.EPOCH, Instant.EPOCH, 1)

    private val kim = Card(
        id = "c1",
        fields = CardFields(
            name = "김민수",
            company = "가나, 주식회사",
            department = "영업팀",
            title = "과장",
            phones = listOf("010-0111-2222", "02-045-6789"),
            email = "kim@example.com",
            address = "서울시 중구 \"세종대로\" 1\n3층",
            website = "https://example.com/a,b",
        ),
        version = 1,
        notes = listOf(note("첫 미팅"), note("=HYPERLINK(\"x\")")),
    )

    private val now = LocalDateTime.of(2026, 11, 28, 9, 5)

    // ---------- CSV ----------

    @Test
    fun csv_starts_with_bom_and_fixed_header_with_crlf() {
        val csv = CardCsv.build(listOf(kim), includeNotes = false)
        assertTrue(csv.startsWith("﻿\"이름\",\"회사\",\"부서\",\"직함\",\"전화1\""))
        val lines = csv.removePrefix(CardCsv.BOM).split("\r\n")
        assertEquals(17, CardCsv.header(false).size)
        assertEquals(18, CardCsv.header(true).size)
        assertEquals("", lines.last()) // 마지막 줄도 CRLF로 끝난다
    }

    @Test
    fun csv_quotes_commas_quotes_and_newlines() {
        val csv = CardCsv.build(listOf(kim), includeNotes = false)
        assertTrue(csv.contains("\"가나, 주식회사\""))
        assertTrue(csv.contains("\"서울시 중구 \"\"세종대로\"\" 1\n3층\""))
    }

    @Test
    fun csv_puts_each_phone_in_own_column_up_to_ten() {
        val many = kim.copy(fields = kim.fields.copy(phones = (1..12).map { "010-0000-%04d".format(it) }))
        val row = CardCsv.build(listOf(many), includeNotes = false).removePrefix(CardCsv.BOM).split("\r\n")[1]
        assertTrue(row.contains("\"010-0000-0010\""))
        assertFalse(row.contains("010-0000-0011"))
        val two = CardCsv.build(listOf(kim), includeNotes = false).removePrefix(CardCsv.BOM).split("\r\n")[1]
        assertTrue(two.startsWith("\"김민수\",\"가나, 주식회사\",\"영업팀\",\"과장\",\"010-0111-2222\",\"02-045-6789\",\"\""))
    }

    @Test
    fun csv_includes_notes_only_when_asked() {
        val without = CardCsv.build(listOf(kim), includeNotes = false)
        assertFalse(without.contains("메모"))
        assertFalse(without.contains("첫 미팅"))
        val with = CardCsv.build(listOf(kim), includeNotes = true)
        // 메모 여러 개는 한 칸에 줄바꿈으로 잇는다. 둘째 메모는 수식으로 시작하지만 첫 글자가 아니라 그대로 둔다
        assertTrue(with.contains("\"첫 미팅\n=HYPERLINK(\"\"x\"\")\""))
    }

    @Test
    fun csv_guards_formula_starts() {
        for (bad in listOf("=1+1", "+82 10-0234-5678", "-2", "@SUM(A1)", "\tx", "\rx", "\nx", "＝1+1", "  =1+1", "　＠x", " =1+1")) {
            assertEquals(bad, "'$bad", CardCsv.guardFormula(bad))
        }
        for (ok in listOf("", "김민수", "010-0234-5678", "a=b", "1-2")) {
            assertEquals(ok, CardCsv.guardFormula(ok))
        }
        val evil = kim.copy(fields = kim.fields.copy(name = "=cmd|' /C calc'!A0"))
        assertTrue(CardCsv.build(listOf(evil), false).contains("\"'=cmd|' /C calc'!A0\""))
    }

    @Test
    fun csv_keeps_korean_as_utf8() {
        val file = buildExport(listOf(kim), ExportFormat.CSV, includeNotes = false, now = now)
        val bytes = file.bytes
        assertEquals(0xEF.toByte(), bytes[0])
        assertEquals(0xBB.toByte(), bytes[1])
        assertEquals(0xBF.toByte(), bytes[2])
        assertTrue(String(bytes, Charsets.UTF_8).contains("김민수"))
        assertEquals("namecard-20261128-0905.csv", file.fileName)
        assertEquals(1, file.count)
    }

    // ---------- VCF ----------

    @Test
    fun vcf_has_required_lines_and_crlf() {
        val vcf = CardVcf.build(listOf(kim), includeNotes = false)
        val lines = vcf.split("\r\n")
        assertEquals("BEGIN:VCARD", lines[0])
        assertEquals("VERSION:3.0", lines[1])
        assertTrue(lines.contains("FN:김민수"))
        assertTrue(lines.contains("N:;김민수;;;"))
        assertTrue(lines.contains("ORG:가나\\, 주식회사;영업팀"))
        assertTrue(lines.contains("TITLE:과장"))
        assertTrue(lines.contains("TEL;TYPE=CELL:010-0111-2222"))
        assertTrue(lines.contains("TEL;TYPE=WORK:02-045-6789"))
        assertTrue(lines.contains("EMAIL;TYPE=INTERNET:kim@example.com"))
        assertTrue(lines.contains("URL:https://example.com/a,b"))
        assertTrue(vcf.endsWith("END:VCARD\r\n"))
        assertFalse(vcf.contains("NOTE"))
    }

    @Test
    fun vcf_escapes_text_and_includes_notes_when_asked() {
        val vcf = CardVcf.build(listOf(kim), includeNotes = true).replace("\r\n ", "") // 접힌 줄 펴기
        assertTrue(vcf.contains("ADR;TYPE=WORK:;;서울시 중구 \"세종대로\" 1\\n3층;;;;"))
        assertTrue(vcf.contains("NOTE:첫 미팅\\n=HYPERLINK(\"x\")"))
        assertEquals("a\\\\b\\;c\\,d\\ne\\nf", CardVcf.escapeText("a\\b;c,d\r\ne\nf"))
    }

    @Test
    fun vcf_uses_company_when_name_missing_and_writes_many_cards() {
        val companyOnly = Card("c2", CardFields(company = "다라상사", phones = listOf("+82 10-0999-8888")), 1)
        val vcf = CardVcf.build(listOf(kim, companyOnly), includeNotes = false)
        assertEquals(2, Regex("BEGIN:VCARD").findAll(vcf).count())
        assertTrue(vcf.contains("FN:다라상사\r\n"))
        assertTrue(vcf.contains("TEL;TYPE=CELL:+82 10-0999-8888"))
    }

    @Test
    fun vcf_folds_long_lines_without_cutting_korean() {
        val long = "가".repeat(60) + "😀" + "나".repeat(10)
        val folded = CardVcf.fold("NOTE:$long")
        assertTrue(folded.size > 1)
        for ((i, line) in folded.withIndex()) {
            assertTrue(line.toByteArray(Charsets.UTF_8).size <= 75)
            if (i > 0) assertTrue(line.startsWith(" "))
        }
        assertEquals("NOTE:$long", folded.first() + folded.drop(1).joinToString("") { it.substring(1) })
        // 짧은 줄은 그대로
        assertEquals(listOf("FN:김민수"), CardVcf.fold("FN:김민수"))
    }

    @Test
    fun phone_type_detects_korean_mobile() {
        assertEquals("CELL", CardVcf.phoneType("010-0234-5678"))
        assertEquals("CELL", CardVcf.phoneType("+82 10-0234-5678"))
        assertEquals("CELL", CardVcf.phoneType("+82 010-0234-5678"))
        assertEquals("WORK", CardVcf.phoneType("02-023-4567"))
        assertEquals("WORK", CardVcf.phoneType("+82 2-023-4567"))
        assertEquals("WORK", CardVcf.phoneType("031-023-4567"))
        assertEquals("WORK", CardVcf.phoneType("+82 1588-1234")) // 대표번호는 휴대폰이 아니다
        assertEquals("WORK", CardVcf.phoneType("1588-1234"))
        assertEquals("CELL", CardVcf.phoneType("0082-10-1234-5678"))
        assertEquals("VOICE", CardVcf.phoneType("+1 415-555-0100"))
    }

    @Test
    fun vcf_url_encodes_spaces() {
        assertEquals("https://example.com/a%20b", CardVcf.uriValue(" https://example.com/a b "))
        assertEquals("https://example.com/x%0Ay", CardVcf.uriValue("https://example.com/x\ny"))
    }
}
