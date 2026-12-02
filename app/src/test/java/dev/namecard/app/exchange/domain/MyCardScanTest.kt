package dev.namecard.app.exchange.domain

import org.junit.Assert.assertEquals
import org.junit.Test

class MyCardScanTest {
    private val typed = CardContent(
        name = "이전 이름",
        company = "이전 회사",
        phones = listOf("010-0000-0001"),
        email = "old@example.com",
        career = "영업 10년",
        interests = "등산",
    )

    @Test
    fun found_values_replace_typed_values_and_blank_results_keep_them() {
        val filled = fillMyCardFromScan(typed, CardContent(name = " 김민수 ", title = "과장", email = ""))
        assertEquals("김민수", filled.name)
        assertEquals("과장", filled.title)
        assertEquals("이전 회사", filled.company)
        assertEquals("old@example.com", filled.email)
    }

    @Test
    fun phones_are_replaced_only_when_the_result_has_one() {
        assertEquals(listOf("010-0000-0001"), fillMyCardFromScan(typed, CardContent(phones = listOf(" ", ""))).phones)
        assertEquals(
            listOf("02-555-1234", "010-1111-2222"),
            fillMyCardFromScan(typed, CardContent(phones = listOf(" 02-555-1234", "", "010-1111-2222"))).phones,
        )
    }

    @Test
    fun career_and_interests_are_never_taken_from_the_result() {
        val filled = fillMyCardFromScan(typed, CardContent(career = "다른 경력", interests = "다른 관심사"))
        assertEquals("영업 10년", filled.career)
        assertEquals("등산", filled.interests)
    }
}
