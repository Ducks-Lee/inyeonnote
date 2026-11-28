package dev.namecard.app.cards.domain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant

// 같은 사람 명함 합치기의 칸 선택 규칙. 서버 plan_merge와 같은 결과를 미리 보여 주는지 본다.
class SamePersonMergeTest {
    private val t0 = Instant.parse("2026-11-01T00:00:00Z")
    private val t1 = Instant.parse("2026-11-28T00:00:00Z")

    // older: 먼저 저장(남길 명함), newer: 나중에 저장(지울 명함)
    private val older = Card(
        "a1", CardFields(name = "김민수", company = "가나", title = "과장", phones = listOf("010-0111-2222"), email = "old@x.com"),
        1, createdAt = t0,
    )
    private val newer = Card(
        "b2", CardFields(name = "김민수", company = "가나전자", title = "", phones = listOf("+82 10-0111-2222", "02-023-4567")),
        3, createdAt = t1,
    )

    @Test
    fun default_takes_newer_value_and_falls_back_to_older_when_blank() {
        val draft = MergeDraft.start(first = newer, second = older) // 보던 명함이 나중 명함인 경우
        assertEquals(MergeSide.FIRST, draft.newerSide)
        val preview = draft.preview()
        assertEquals("가나전자", preview.company) // 나중 명함 값
        assertEquals("과장", preview.title) // 나중 명함이 비어 먼저 명함 값
        assertEquals("old@x.com", preview.email)
        assertEquals(listOf(CardField.COMPANY, CardField.TITLE, CardField.EMAIL), draft.differingFields)
        assertEquals(listOf(CardField.COMPANY.key to "가나"), draft.leftOver())
    }

    @Test
    fun phones_union_removes_same_number_in_other_format_and_puts_newer_first() {
        val draft = MergeDraft.start(older, newer)
        assertEquals(MergeSide.SECOND, draft.newerSide)
        assertEquals(listOf("+82 10-0111-2222", "02-023-4567"), draft.unionPhones)
        assertFalse(draft.needsPhonePick)
        assertNull(draft.toRequest().phones) // 10개 이하면 보내지 않는다(서버가 합친다)
    }

    @Test
    fun choosing_side_changes_preview_left_over_and_request() {
        val draft = MergeDraft.start(older, newer).choose(CardField.COMPANY, MergeSide.FIRST).choose(CardField.TITLE, MergeSide.SECOND)
        assertEquals("가나", draft.preview().company)
        assertEquals("", draft.preview().title) // 빈 값을 고르면 칸이 빈다
        assertEquals(listOf(CardField.COMPANY.key to "가나전자", CardField.TITLE.key to "과장"), draft.leftOver())
        val request = draft.toRequest()
        // 값이 다른 칸은 모두 보낸다(고르지 않은 이메일도 기본값 그대로)
        assertEquals(
            mapOf(CardField.COMPANY to MergeSide.FIRST, CardField.TITLE to MergeSide.SECOND, CardField.EMAIL to MergeSide.FIRST),
            request.choices,
        )
        assertFalse(CardField.NAME in request.choices) // 같은 값은 보내지 않는다
    }

    @Test
    fun same_created_at_uses_larger_id_as_newer_like_server() {
        val a = older.copy(id = "z9", createdAt = t0)
        val b = newer.copy(id = "a1", createdAt = t0)
        assertEquals(MergeSide.FIRST, MergeDraft.start(a, b).newerSide)
    }

    private fun phones(prefix: String, n: Int) = (1..n).map { "010-$prefix-%04d".format(it) }

    @Test
    fun more_than_ten_phones_requires_pick_and_preselects_newer_first_ten() {
        val a = older.copy(fields = older.fields.copy(phones = phones("0100", 6)))
        val b = newer.copy(fields = newer.fields.copy(phones = phones("0200", 6)))
        val draft = MergeDraft.start(a, b)
        assertTrue(draft.needsPhonePick)
        assertEquals(10, draft.pickedPhones.size)
        assertEquals(phones("0200", 6) + phones("0100", 4), draft.pickedPhones)
        assertTrue(draft.canSubmit)
        // 10개를 골랐으면 더 고를 수 없다
        assertEquals(draft, draft.togglePhone("010-0100-0005"))
        // 하나를 빼면 빠진 번호가 예전 정보에 들어가고, 다시 고를 수 있다
        val less = draft.togglePhone("010-0200-0001")
        assertEquals(9, less.pickedPhones.size)
        assertTrue(PHONES_KEY to "010-0200-0001" in less.leftOver())
        val swapped = less.togglePhone("010-0100-0005")
        assertEquals(10, swapped.pickedPhones.size)
        assertEquals(swapped.pickedPhones, swapped.toRequest().phones)
        // 하나도 고르지 않으면 보낼 수 없다
        var none = draft
        draft.pickedPhones.forEach { none = none.togglePhone(it) }
        assertFalse(none.canSubmit)
    }

    @Test
    fun refreshed_keeps_choices_and_drops_vanished_phones() {
        val draft = MergeDraft.start(older, newer).choose(CardField.COMPANY, MergeSide.FIRST)
        val latestNewer = newer.copy(fields = newer.fields.copy(company = "가나테크"), version = 4)
        val next = draft.refreshed(older, latestNewer)
        assertEquals(MergeSide.FIRST, next.sideFor(CardField.COMPANY))
        assertEquals(4, next.toRequest().secondVersion)
        assertEquals("가나", next.preview().company)
    }

    @Test
    fun request_parts_round_trip_for_saving_and_reject_broken_parts() {
        val request = MergeRequest(
            "a1", 2, "b2", 5,
            mapOf(CardField.TITLE to MergeSide.SECOND, CardField.NAME to MergeSide.FIRST),
            listOf("010-1", "02-2"),
        )
        assertEquals(request, MergeRequest.fromParts(request.toParts()))
        val noPhones = request.copy(choices = emptyMap(), phones = null)
        assertEquals(noPhones, MergeRequest.fromParts(noPhones.toParts()))
        assertNull(MergeRequest.fromParts(listOf("a1", "x")))
        assertNull(MergeRequest.fromParts(request.toParts() + "덧붙음"))
    }

    @Test
    fun restored_from_request_reapplies_choices_and_picked_phones() {
        val a = older.copy(fields = older.fields.copy(phones = phones("0100", 6)))
        val b = newer.copy(fields = newer.fields.copy(phones = phones("0200", 6)))
        val sent = MergeRequest("a1", 1, "b2", 3, mapOf(CardField.COMPANY to MergeSide.FIRST), phones("0100", 6) + phones("0200", 4))
        val draft = MergeDraft.start(a, b).restoredFrom(sent)
        assertEquals(MergeSide.FIRST, draft.sideFor(CardField.COMPANY))
        assertEquals(sent.phones!!.toSet(), draft.pickedPhones.toSet())
    }

    @Test
    fun delete_warning_names_merged_cards() {
        assertNull(deleteUndoLossWarning(emptyList()))
        assertTrue(deleteUndoLossWarning(listOf(MergeRecord("m1", "", t0, t1)))!!.contains("이름 없는 명함"))
    }

    @Test
    fun phone_key_matches_server_rule() {
        assertEquals("01002345678", phoneKey("+82 10-0234-5678"))
        assertEquals("01002345678", phoneKey("+82 (0)10 0234 5678"))
        assertEquals("0202345678", phoneKey("02-0234-5678"))
    }

    @Test
    fun chained_warning_only_when_card_to_delete_has_undoable_records() {
        assertNull(chainedMergeWarning(emptyList()))
        val warning = chainedMergeWarning(listOf(MergeRecord("m1", "이영희", t0, t1)))
        assertNotNull(warning)
        assertTrue(warning!!.contains("이영희"))
    }
}
