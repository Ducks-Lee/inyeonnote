package dev.namecard.app.cards.domain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class CardMergeTest {
    private val base = CardFields(name = "김민수", company = "가나", title = "과장", phones = listOf("010-1111-2222"))

    @Test
    fun untouched_fields_take_latest_and_my_edits_stay() {
        val mine = base.copy(title = "팀장 ")
        val latest = base.copy(company = "다라")
        val merged = mergeAfterConflict(base, mine, latest)
        assertEquals("다라", merged.fields.company)
        assertEquals("팀장 ", merged.fields.title) // 입력한 그대로 둔다(저장할 때 정리)
        assertTrue(merged.conflicts.isEmpty())
    }

    @Test
    fun both_sides_changed_differently_is_a_conflict() {
        val merged = mergeAfterConflict(base, base.copy(title = "팀장"), base.copy(title = "부장"))
        assertEquals("팀장", merged.fields.title)
        assertEquals(mapOf("title" to "부장"), merged.conflicts)
    }

    @Test
    fun both_sides_changed_to_same_value_is_not_a_conflict() {
        val merged = mergeAfterConflict(base, base.copy(title = "팀장"), base.copy(title = "팀장"))
        assertTrue(merged.conflicts.isEmpty())
    }

    @Test
    fun phones_are_compared_as_one_list_after_cleanup() {
        // 빈 칸만 덧붙인 것은 고친 것이 아니다
        val notEdited = mergeAfterConflict(base, base.copy(phones = listOf("010-1111-2222", "")), base.copy(phones = listOf("010-9999-0000")))
        assertEquals(listOf("010-9999-0000"), notEdited.fields.phones)
        assertTrue(notEdited.conflicts.isEmpty())

        val edited = mergeAfterConflict(
            base,
            base.copy(phones = listOf("010-3333-4444")),
            base.copy(phones = listOf("010-5555-6666", "02-123-4567")),
        )
        assertEquals(listOf("010-3333-4444"), edited.fields.phones)
        assertEquals(mapOf(PHONES_KEY to "010-5555-6666, 02-123-4567"), edited.conflicts)
    }

    @Test
    fun cleared_field_elsewhere_shows_empty_conflict_value() {
        val merged = mergeAfterConflict(base, base.copy(company = "마바"), base.copy(company = ""))
        assertEquals(mapOf("company" to ""), merged.conflicts)
    }

    @Test
    fun earlier_unresolved_conflict_survives_second_reload() {
        // 첫 다시 불러오기: 직함이 충돌로 표시됨. 그 뒤 다른 곳에서 회사만 고쳐 또 다시 불러온다.
        val first = base.copy(title = "부장")
        val mine = base.copy(title = "팀장")
        val second = first.copy(company = "다라")
        val merged = mergeAfterConflict(first, mine, second, previousConflicts = setOf("title"))
        assertEquals(mapOf("title" to "부장"), merged.conflicts)
        assertEquals("다라", merged.fields.company)
        // 내 값이 최신 값과 같아졌으면 표시를 남기지 않는다
        assertTrue(mergeAfterConflict(first, mine, second.copy(title = "팀장"), setOf("title")).conflicts.isEmpty())
    }

    @Test
    fun note_length_counts_like_server() {
        assertEquals(1, noteLength("가\u0085")) // 서버(Python strip)처럼 끝의 다음 줄 문자도 뺀다
        assertEquals(3, noteLength("  가나다 \n"))
        assertEquals(2, noteLength("😀a")) // 이모지도 한 글자
        assertEquals(NOTE_MAX_LENGTH + 1, noteLength("가".repeat(NOTE_MAX_LENGTH + 1)))
    }
}
