package dev.namecard.app.cards.domain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CardScanTest {
    @Test
    fun scaled_size_keeps_ratio_and_small_photos() {
        assertEquals(1024 to 768, scaledSize(4000, 3000))
        assertEquals(576 to 1024, scaledSize(2250, 4000))
        assertEquals(800 to 450, scaledSize(800, 450))
        assertEquals(1024 to 1, scaledSize(9000, 2))
    }

    @Test
    fun sample_size_never_goes_below_max_edge() {
        assertEquals(2, decodeSampleSize(4000, 3000)) // 2000 ≥ 1024, 1000 < 1024
        assertEquals(1, decodeSampleSize(2000, 1500))
        assertEquals(4, decodeSampleSize(4096, 3072))
        assertEquals(1, decodeSampleSize(800, 600))
    }

    @Test
    fun fill_from_scan_overwrites_only_read_fields() {
        val typed = CardFields(name = "김민", email = "old@a.kr", phones = listOf("010-0000-0000"), address = "서울")
        val scanned = CardFields(name = " 김민수 ", company = "한빛물산", phones = listOf("010-2345-6789", " "))
        val filled = fillFromScan(typed, scanned)
        assertEquals("김민수", filled.name)
        assertEquals("한빛물산", filled.company)
        assertEquals("old@a.kr", filled.email) // 결과가 빈 칸은 그대로
        assertEquals("서울", filled.address)
        assertEquals(listOf("010-2345-6789"), filled.phones)
        assertEquals(listOf("010-0000-0000"), fillFromScan(typed, CardFields()).phones)
    }

    @Test
    fun other_text_is_appended_once() {
        assertEquals("F. 02-555-1235", appendOtherText("", "F. 02-555-1235"))
        assertEquals("내 메모\nF. 02-555-1235", appendOtherText("내 메모  ", "F. 02-555-1235"))
        assertEquals("내 메모\nF. 02-555-1235", appendOtherText("내 메모\nF. 02-555-1235", "F. 02-555-1235"))
        assertEquals("내 메모", appendOtherText("내 메모", " "))
    }

    @Test
    fun only_temporary_failures_are_retryable() {
        assertTrue(scanRetryable(CardError.Network(RuntimeException())))
        assertTrue(scanRetryable(CardError.Server(502, "읽지 못함")))
        assertTrue(scanRetryable(CardError.Server(409, "처리 중")))
        assertFalse(scanRetryable(CardError.Server(429, "한도")))
        assertFalse(scanRetryable(CardError.Server(503, "꺼짐")))
        assertFalse(scanRetryable(CardError.Invalid(emptyList(), "읽을 수 없는 사진")))
    }
}
