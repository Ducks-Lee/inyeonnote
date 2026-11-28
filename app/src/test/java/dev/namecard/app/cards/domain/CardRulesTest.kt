package dev.namecard.app.cards.domain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CardRulesTest {
    @Test
    fun normalized_trims_and_drops_blank_phones() {
        val f = CardFields(name = "  김민수 ", phones = listOf(" 010-0234-5678 ", "  ", ""))
        val n = f.normalized()
        assertEquals("김민수", n.name)
        assertEquals(listOf("010-0234-5678"), n.phones)
    }

    @Test
    fun changes_contain_only_changed_fields() {
        val before = CardFields(name = "김민수", company = "가나", phones = listOf("010-0111-2222"))
        val after = before.copy(company = "다라")
        val changes = CardChanges.between(before, after)
        assertEquals(mapOf(CardField.COMPANY to "다라"), changes.text)
        assertNull(changes.phones)
    }

    @Test
    fun phone_change_sends_whole_list_and_no_change_is_empty() {
        val before = CardFields(name = "김민수", phones = listOf("010-0111-2222"))
        assertEquals(listOf<String>(), CardChanges.between(before, before.copy(phones = emptyList())).phones)
        assertTrue(CardChanges.between(before, before).isEmpty)
    }

    @Test
    fun display_name_falls_back_to_company() {
        assertEquals("가나상사", CardFields(company = "가나상사").displayName)
    }

    @Test
    fun request_key_reused_for_same_content_and_renewed_for_changed_content() {
        var n = 0
        val keys = RequestKeys { "key-${++n}" }
        val a = CardFields(name = "김민수")
        val first = keys.forContent(a)
        assertEquals(first, keys.forContent(a))
        assertNotEquals(first, keys.forContent(a.copy(name = "김민지")))
    }

    @Test
    fun request_key_depends_on_first_notes_too() {
        var n = 0
        val keys = RequestKeys { "key-${++n}" }
        val a = CardFields(name = "김민수")
        val first = keys.forContent(a, listOf(NoteDraft("메모")))
        assertEquals(first, keys.forContent(a, listOf(NoteDraft("메모"))))
        assertNotEquals(first, keys.forContent(a, listOf(NoteDraft("다른 메모"))))
        // 전화번호와 메모의 경계가 다르면 다른 내용이다
        val phoneLike = keys.forContent(a.copy(phones = listOf("typed", "x")))
        assertNotEquals(phoneLike, keys.forContent(a, listOf(NoteDraft("x"))))
    }

    @Test
    fun name_with_company_tells_same_names_apart() {
        assertEquals("박준호 · (주)케이테크솔루션", CardFields(name = " 박준호 ", company = "(주)케이테크솔루션").nameWithCompany)
        assertEquals("박준호", CardFields(name = "박준호", company = "  ").nameWithCompany)
        assertEquals("(주)케이테크솔루션", CardFields(company = "(주)케이테크솔루션").nameWithCompany) // 이름이 없으면 회사만
        assertEquals("", CardFields().nameWithCompany)
    }

    @Test
    fun same_content_ignores_spaces_and_blank_phone_rows() {
        val a = CardFields(name = "김민수", phones = listOf("010-0111-2222"))
        assertTrue(a.sameContentAs(CardFields(name = " 김민수 ", phones = listOf("010-0111-2222", ""))))
        assertFalse(a.sameContentAs(a.copy(title = "팀장")))
    }

    private val searchCard = CardFields(
        name = "박준호", company = "(주)케이테크솔루션", department = "연구소 AI팀", title = "책임연구원",
        phones = listOf("010-0555-1212", "031-023-4567"), email = "Junho.Park@ktech.com",
    )

    @Test
    fun search_finds_by_name_company_department_title_and_email_ignoring_case_and_spaces() {
        assertTrue(searchCard.matches("준호"))
        assertTrue(searchCard.matches("  케이테크 "))
        assertTrue(searchCard.matches("ai팀"))
        assertTrue(searchCard.matches("책임"))
        assertTrue(searchCard.matches("junho.park"))
        assertFalse(searchCard.matches("김민수"))
    }

    @Test
    fun search_compares_phone_numbers_without_hyphens() {
        assertTrue(searchCard.matches("01005551212"))
        assertTrue(searchCard.matches("0555-1212"))
        assertTrue(searchCard.matches("031 023"))
        assertFalse(searchCard.matches("010-9999"))
    }

    @Test
    fun search_handles_non_breaking_spaces_and_korean_country_code() {
        assertTrue(searchCard.matches("010 0555 1212")) // 웹에서 복사한 줄바꿈 없는 공백
        assertTrue(searchCard.matches("+82 10-0555-1212"))
        assertTrue(searchCard.matches("+82 (0)10 0555 1212"))
        assertTrue(CardFields(phones = listOf("+82 10-0555-1212")).matches("010-0555-1212"))
    }

    @Test
    fun blank_search_matches_everything_and_punctuation_alone_matches_nothing() {
        assertTrue(searchCard.matches(""))
        assertTrue(searchCard.matches("   "))
        assertFalse(searchCard.matches("-"))
        assertFalse(CardFields(name = "이영희").matches("()"))
    }
}
