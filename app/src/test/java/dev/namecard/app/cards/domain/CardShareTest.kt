package dev.namecard.app.cards.domain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.Instant

class CardShareTest {
    @Test
    fun contact_values_join_department_and_title_and_mark_mobile_numbers() {
        val draft = contactDraftOf(
            CardFields(
                name = " 박준호 ", company = "(주)케이테크", department = "연구소", title = "책임연구원",
                phones = listOf("031-023-4567", "010-0555-1212", " "), email = "a@b.com", address = "대전", website = "ktech.com",
            ),
        )
        assertEquals("박준호", draft.name)
        assertEquals("연구소 책임연구원", draft.jobTitle)
        assertEquals(
            listOf(ContactPhone("031-023-4567", PhoneKind.WORK), ContactPhone("010-0555-1212", PhoneKind.MOBILE)),
            draft.phones,
        )
        assertEquals("ktech.com", draft.website)
    }

    @Test
    fun job_title_is_only_the_part_that_exists() {
        assertEquals("책임연구원", contactDraftOf(CardFields(title = "책임연구원")).jobTitle)
        assertEquals("연구소", contactDraftOf(CardFields(department = "연구소")).jobTitle)
    }

    @Test
    fun phone_kind_handles_country_code_and_separators() {
        assertEquals(PhoneKind.MOBILE, phoneKindOf("+82 10-0234-5678"))
        assertEquals(PhoneKind.MOBILE, phoneKindOf("(010) 1234.5678"))
        assertEquals(PhoneKind.MOBILE, phoneKindOf("011-123-4567"))
        assertEquals(PhoneKind.WORK, phoneKindOf("02-023-4567"))
        assertEquals(PhoneKind.WORK, phoneKindOf("070-0234-5678"))
        assertEquals(PhoneKind.WORK, phoneKindOf("1588-1234"))
    }

    @Test
    fun incoming_text_combines_subject_and_text_without_repeating_title() {
        assertEquals("회의 메모\n내용", incomingNoteText("회의 메모", "내용"))
        assertEquals("회의 메모\n내용", incomingNoteText("회의 메모", "회의 메모\n내용"))
        assertEquals("내용", incomingNoteText(null, "  내용  "))
        assertEquals("제목만", incomingNoteText("제목만", " "))
        assertNull(incomingNoteText(" ", null))
    }

    @Test
    fun incoming_text_is_cut_at_limit_without_splitting_two_unit_characters() {
        val long = "가".repeat(INCOMING_TEXT_LIMIT + 50)
        assertEquals(INCOMING_TEXT_LIMIT, incomingNoteText(null, long)!!.length)
        val emojiAtEdge = "가".repeat(INCOMING_TEXT_LIMIT - 1) + "😀" + "끝"
        val cut = incomingNoteText(null, emojiAtEdge)!!
        assertEquals(INCOMING_TEXT_LIMIT - 1, cut.length)
        assertEquals(false, cut.last().isHighSurrogate())
    }

    @Test
    fun note_share_text_is_only_the_note_text() {
        val t = Instant.parse("2026-11-28T00:00:00Z")
        assertEquals("메모 글", noteShareText(Note("n1", " 메모 글 \n", NoteSource.TYPED, t, t, 1)))
    }
}
