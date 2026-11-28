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
        val f = CardFields(name = "  김민수 ", phones = listOf(" 010-1234-5678 ", "  ", ""))
        val n = f.normalized()
        assertEquals("김민수", n.name)
        assertEquals(listOf("010-1234-5678"), n.phones)
    }

    @Test
    fun changes_contain_only_changed_fields() {
        val before = CardFields(name = "김민수", company = "가나", phones = listOf("010-1111-2222"))
        val after = before.copy(company = "다라")
        val changes = CardChanges.between(before, after)
        assertEquals(mapOf(CardField.COMPANY to "다라"), changes.text)
        assertNull(changes.phones)
    }

    @Test
    fun phone_change_sends_whole_list_and_no_change_is_empty() {
        val before = CardFields(name = "김민수", phones = listOf("010-1111-2222"))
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
        val a = CardFields(name = "김민수", phones = listOf("010-1111-2222"))
        assertTrue(a.sameContentAs(CardFields(name = " 김민수 ", phones = listOf("010-1111-2222", ""))))
        assertFalse(a.sameContentAs(a.copy(title = "팀장")))
    }
}
